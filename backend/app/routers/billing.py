"""對帳與拆帳（UC-08、UC-09、UC-10、FR-13、FR-16~FR-18）。

**為什麼發票與拆帳放同一個檔案**：它們共用「誰參與、每人餐點多少錢」這組查詢，
而且是同一條流程的前後兩步（輸入帳單 → 按下拆帳）。拆兩個檔案的話，
那組查詢要嘛複製兩份、要嘛一個 router 去 import 另一個 router。
這也跟 `app/models/billing.py` 的分組一致（對帳／拆帳／收款同屬帳務這個功能）。

這一層只做參數驗證、查資料、呼叫 service、組回應（AGENTS.md 3.4）。
金額怎麼算在 `app/services/split_service.py`，能不能算在
`app/services/invoice_service.py`。

## 這個檔案裡三條最容易出事的規則

1. **餐點小計只算已送出的訂單**（`order_service.SUBMITTED_STATUSES`）。
   跟訂單看板用同一個常數，兩邊的數字才會一致
2. **帳單一改，既有的拆帳結果就作廢**——不作廢的話團員會看到用舊帳單算出來的金額
3. **有人回報轉帳或團長標記收款後，就不准重算**（收款紀錄見 `routers/payments.py`）
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from app.dependencies import (
    DbSession,
    enforce_cutoff,
    get_current_actor,
    get_group_or_404,
    require_group_leader,
    require_membership,
    require_unsettled_group_leader,
)
from app.models.billing import Invoice, Payment, Split
from app.models.core import Group, GroupMember, RoleEnum
from app.models.order import Order, OrderItem
from app.schemas.auth import ActorRead
from app.schemas.invoice import DiscrepancyRead, InvoiceRead, InvoiceUpsert
from app.schemas.payment import MyPaymentRead
from app.schemas.split import MySplitRead, SplitBoardRead, SplitRead
from app.services import (
    invoice_service,
    order_service,
    payment_service,
    split_service,
)
from app.services.split_service import (
    InvoiceCharges,
    MemberMealTotal,
    SplitInvariantError,
)

router = APIRouter(prefix="/api/groups/{group_id}", tags=["billing"])

#: 422 = 語法正確但語意不合法。寫數字而不是 Starlette 的常數，
#: 理由同其他 router：那個常數的名字正在改，寫數字才不會因套件版本而壞
HTTP_422_UNPROCESSABLE = 422

LeaderGroup = Annotated[Group, Depends(require_group_leader)]
#: 會改資料的端點用這個：結案後擋下（D-2）。只讀的端點照舊用 LeaderGroup
UnsettledLeaderGroup = Annotated[Group, Depends(require_unsettled_group_leader)]


def _reject(message: str) -> HTTPException:
    return HTTPException(status_code=HTTP_422_UNPROCESSABLE, detail=message)


# ---------------------------------------------------------------------------
# 共用查詢
# ---------------------------------------------------------------------------


def _meal_totals_by_member(db: DbSession, group_id: int) -> dict[int, int]:
    """每位成員「已送出訂單」的餐點小計，沒送出的人不會出現在回傳的 dict 裡。

    過濾條件用 `order_service.SUBMITTED_STATUSES`，跟訂單看板完全相同。
    草稿不算數——那個人進了點餐畫面但沒按送出，截單後訂單不會成立，
    自然也不該收他的錢。

    用 `outerjoin` 接品項而不是 `join`：理論上不會有沒有品項的已送出訂單
    （送出前一定至少點一樣），但真的發生時 inner join 會讓那個人**整列消失**，
    變成「他明明送出了卻沒被算進拆帳」。outerjoin 會給他 0，
    至少人還在名單上，看得出來不對勁。
    """
    rows = db.execute(
        select(
            Order.group_member_id,
            func.coalesce(func.sum(OrderItem.subtotal_int), 0),
        )
        .join(GroupMember, GroupMember.id == Order.group_member_id)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .where(
            GroupMember.group_id == group_id,
            Order.status.in_(order_service.SUBMITTED_STATUSES),
        )
        .group_by(Order.group_member_id)
    ).all()
    return {member_id: int(total) for member_id, total in rows}


def _participants(
    db: DbSession, group_id: int
) -> tuple[list[GroupMember], dict[int, int], int]:
    """決定誰要參與這次拆帳。

    回傳 `(參與者, 每人餐點小計, 被排除的人數)`。

    ## 規則（2026-09-26 定案，需求文件沒寫，這裡補上依據）

    - **有送出訂單的人** → 參與。他點了東西，要付錢
    - **只停在草稿、或根本沒點的人** → **不參與**。他們沒有訂到任何東西，
      要他們分攤外送費說不過去
    - **團長一律參與**，即使他自己沒點餐。因為 BR-06 第 4 步是
      「團長的金額 ＝ 實付總額 − Σ 團員」，尾差必須有人承接（BR-07）；
      把團長排除在外，尾差就會無處可去，不變式直接破掉

    📌 需求文件（UC-09、BR-06）只說「計算每位團員應付金額」，沒有定義
    「加入了但沒點餐的人算不算」。上面的判準是從「沒訂到東西就不用付錢」
    這個常識推出來的，**不是文件明文**——列在這裡是為了讓之後 review 的人
    知道這是一個決定，不是照抄。
    """
    meal_by_member = _meal_totals_by_member(db, group_id)
    members = db.scalars(
        select(GroupMember)
        .where(GroupMember.group_id == group_id)
        .order_by(GroupMember.id)
    ).all()

    participants = [
        m for m in members if m.id in meal_by_member or m.role is RoleEnum.LEADER
    ]
    return participants, meal_by_member, len(members) - len(participants)


def _get_invoice(db: DbSession, group_id: int) -> Invoice | None:
    """取這個團的帳單。一個團只有一張——重填是覆蓋，不是新增一張。"""
    return db.scalar(select(Invoice).where(Invoice.group_id == group_id))


def _charges(invoice: Invoice) -> InvoiceCharges:
    """把資料表的列轉成 service 層看得懂的純資料。

    service 層刻意不 import SQLAlchemy（AGENTS.md 3.4），所以要在這裡轉一手。
    """
    return InvoiceCharges(
        total_amount_int=invoice.total_amount_int,
        delivery_fee_int=invoice.delivery_fee_int,
        service_fee_int=invoice.service_fee_int,
        discount_int=invoice.discount_int,
    )


def _existing_splits(db: DbSession, group_id: int) -> list[Split]:
    """這個團已經算過的拆帳結果。"""
    return list(
        db.scalars(
            select(Split)
            .join(GroupMember, GroupMember.id == Split.group_member_id)
            .where(GroupMember.group_id == group_id)
            .order_by(Split.id)
        ).all()
    )


def _payments_of(db: DbSession, splits: list[Split]) -> list[Payment]:
    if not splits:
        return []
    return list(
        db.scalars(
            select(Payment).where(Payment.split_id.in_([s.id for s in splits]))
        ).all()
    )


def _ensure_payments_untouched(db: DbSession, splits: list[Split]) -> None:
    """有人動作過收款，就不准動拆帳結果。

    ## 2026-09-29 改寫（D-1）

    原本的規則是「**只要有任何收款紀錄**就擋」——當時 `payment` 表是空的，
    這條防線是預先架著的。D-1 之後拆帳一算好就會替每個人建收款紀錄，
    照原規則，團長改帳單後就永遠不能重算了。

    現在只擋「**團長已標記收到**」或「**團員已回報轉帳**」的情況
    （`payment_service.is_acted_on`）：重算會改變金額，而那些人可能已經照舊金額
    轉帳或收款了。還沒有人動作之前，收款紀錄跟著拆帳一起刪掉重建即可。
    """
    for payment in _payments_of(db, splits):
        if payment_service.is_acted_on(payment.status, payment.reported_account_last5):
            raise _reject(
                "已經有人回報轉帳或標記收款了，不能重算拆帳。"
                "需要更正金額，請先到收款頁取消那些標記"
            )


def _clear_splits(db: DbSession, group_id: int) -> None:
    """清掉舊的拆帳結果與還沒動作過的收款紀錄。

    呼叫前務必先跑 `_ensure_payments_untouched`。
    收款紀錄要先刪：它指向 `split.id`，反過來刪會違反外鍵。
    """
    splits = _existing_splits(db, group_id)
    for payment in _payments_of(db, splits):
        db.delete(payment)
    db.flush()
    for old in splits:
        db.delete(old)
    db.flush()


def _create_payments(db: DbSession, group_id: int) -> None:
    """替每個要付錢的人建一筆收款紀錄。

    📌 備註碼（原 FR-22a）2026-09-29 起不再顯示，但欄位非空，所以照樣產生。

    ⚠️ **團長沒有收款紀錄**：他那份是自己負擔的，不用轉給誰。
    備註碼有唯一約束；隨機產生時撞到已存在的就重抽（6 位數字 100 萬種，很少撞到）。
    """
    rows = db.execute(
        select(Split, GroupMember)
        .join(GroupMember, GroupMember.id == Split.group_member_id)
        .where(GroupMember.group_id == group_id)
    ).all()
    for split, member in rows:
        if member.role is RoleEnum.LEADER:
            continue
        code = payment_service.generate_transfer_code()
        while db.scalar(select(Payment.id).where(Payment.transfer_note_code == code)):
            code = payment_service.generate_transfer_code()
        db.add(Payment(split_id=split.id, transfer_note_code=code))
        db.flush()  # 讓下一輪的查重看得到這一筆


def _to_invoice_read(db: DbSession, invoice: Invoice) -> InvoiceRead:
    """組帳單回應，順便算出「跟訂單對不對得起來」。"""
    meal_total = sum(_meal_totals_by_member(db, invoice.group_id).values())
    discrepancy = invoice_service.compare_with_orders(_charges(invoice), meal_total)

    return InvoiceRead(
        id=invoice.id,
        group_id=invoice.group_id,
        total_amount_int=invoice.total_amount_int,
        delivery_fee_int=invoice.delivery_fee_int,
        service_fee_int=invoice.service_fee_int,
        discount_int=invoice.discount_int,
        created_at=invoice.created_at,
        submitted_meal_total_int=meal_total,
        discrepancy=(
            None
            if discrepancy is None
            else DiscrepancyRead(
                expected_total_int=discrepancy.expected_total_int,
                actual_total_int=discrepancy.actual_total_int,
                difference_int=discrepancy.difference_int,
                message=discrepancy.message,
            )
        ),
    )


def _to_split_read(split: Split, member: GroupMember) -> SplitRead:
    return SplitRead(
        id=split.id,
        group_member_id=split.group_member_id,
        display_name=member.display_name,
        is_leader=member.role is RoleEnum.LEADER,
        meal_amount_int=split.meal_amount_int,
        delivery_share_int=split.delivery_share_int,
        service_fee_share_int=split.service_fee_share_int,
        discount_share_int=split.discount_share_int,
        remainder_adjustment_int=split.remainder_adjustment_int,
        final_amount_int=split.final_amount_int,
        created_at=split.created_at,
        updated_at=split.updated_at,
    )


def _split_board(db: DbSession, group: Group) -> SplitBoardRead:
    """組團長的拆帳總覽。找不到帳單或還沒拆帳就 404。"""
    invoice = _get_invoice(db, group.id)
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="還沒輸入帳單金額"
        )

    rows = db.execute(
        select(Split, GroupMember)
        .join(GroupMember, GroupMember.id == Split.group_member_id)
        .where(GroupMember.group_id == group.id)
        .order_by(Split.id)
    ).all()
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="還沒算過拆帳"
        )

    splits = [_to_split_read(split, member) for split, member in rows]
    _, _, excluded = _participants(db, group.id)

    return SplitBoardRead(
        splits=splits,
        invoice=_to_invoice_read(db, invoice),
        total_final_amount_int=sum(s.final_amount_int for s in splits),
        participant_count=len(splits),
        excluded_count=excluded,
    )


# ---------------------------------------------------------------------------
# 團長：輸入帳單（UC-08、FR-13）
# ---------------------------------------------------------------------------


@router.put("/invoice", response_model=InvoiceRead)
def upsert_invoice(
    payload: InvoiceUpsert, db: DbSession, group: UnsettledLeaderGroup
) -> InvoiceRead:
    """輸入或更正這次團購的實付金額（FR-13）。

    用 PUT 是因為**一個團只有一張帳單**，重填是覆蓋而不是新增一張。
    它也是冪等的：同樣的數字送兩次，結果一樣。

    **改帳單會把既有的拆帳結果刪掉**。不刪的話，團員打開「我要付多少」
    會看到用舊帳單算出來的金額，而畫面上完全沒有線索顯示它已經過期——
    這種錯誤比直接報錯嚴重得多。刪掉之後團長要重按一次「計算拆帳」。
    """
    # 用 require_group_leader 取團不會經過 enforce_cutoff，要自己叫一次
    is_past = enforce_cutoff(db, group)

    try:
        invoice_service.ensure_can_enter_invoice(is_past)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    charges = InvoiceCharges(
        total_amount_int=payload.total_amount_int,
        delivery_fee_int=payload.delivery_fee_int,
        service_fee_int=payload.service_fee_int,
        discount_int=payload.discount_int,
    )
    try:
        invoice_service.validate_charges(charges)
    except ValueError as exc:
        raise _reject(str(exc)) from exc

    # 帳單一動，舊的拆帳就作廢——但已經開始收款就不准動
    _ensure_payments_untouched(db, _existing_splits(db, group.id))
    _clear_splits(db, group.id)

    invoice = _get_invoice(db, group.id)
    if invoice is None:
        invoice = Invoice(
            group_id=group.id,
            total_amount_int=charges.total_amount_int,
            delivery_fee_int=charges.delivery_fee_int,
            service_fee_int=charges.service_fee_int,
            discount_int=charges.discount_int,
        )
        db.add(invoice)
    else:
        invoice.total_amount_int = charges.total_amount_int
        invoice.delivery_fee_int = charges.delivery_fee_int
        invoice.service_fee_int = charges.service_fee_int
        invoice.discount_int = charges.discount_int
    db.flush()
    db.commit()

    return _to_invoice_read(db, invoice)


@router.get("/invoice", response_model=InvoiceRead)
def read_invoice(db: DbSession, group: LeaderGroup) -> InvoiceRead:
    """看目前輸入的帳單，連同跟訂單的差額提示。"""
    invoice = _get_invoice(db, group.id)
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="還沒輸入帳單金額"
        )
    return _to_invoice_read(db, invoice)


# ---------------------------------------------------------------------------
# 團長：計算與檢視拆帳（UC-09、FR-16~FR-18）
# ---------------------------------------------------------------------------


@router.post("/split", response_model=SplitBoardRead)
def compute_split(db: DbSession, group: UnsettledLeaderGroup) -> SplitBoardRead:
    """算出每個人要付多少，並寫進資料庫（UC-09、BR-06）。

    重按一次就整批重算（先刪後寫）。之所以不是「有就不算」，是因為團長
    很可能發現帳單打錯、回去改完再算一次——那是預期中的操作。

    寫入前會驗兩條不變式，任何一條不成立就整筆拒絕，不寫半套：

    1. Σ 每個人的應付 ≡ 實付總額（`verify_invariant`）
    2. 每個人的四段金額相加 ≡ 他的應付（`verify_amount_breakdown`）

    金額算錯而且沒人發現，比當場報錯嚴重得多。
    """
    is_past = enforce_cutoff(db, group)
    invoice = _get_invoice(db, group.id)
    participants, meal_by_member, _ = _participants(db, group.id)

    try:
        invoice_service.ensure_can_split(
            is_past_cutoff=is_past,
            has_invoice=invoice is not None,
            participant_count=len(participants),
        )
    except ValueError as exc:
        raise _reject(str(exc)) from exc
    assert invoice is not None  # mypy：上面的檢查已經保證有帳單

    meal_totals = [
        MemberMealTotal(
            group_member_id=member.id,
            meal_amount_int=meal_by_member.get(member.id, 0),
            is_leader=member.role is RoleEnum.LEADER,
        )
        for member in participants
    ]

    try:
        results = split_service.calculate_split(
            members=meal_totals,
            charges=_charges(invoice),
            split_method=group.split_method,
            remainder_strategy=group.remainder_strategy,
        )
    except ValueError as exc:
        # 輸入不合法（沒有團長、不支援的分攤方法）——是資料的問題，回 422
        raise _reject(str(exc)) from exc
    except SplitInvariantError as exc:
        # 算出來的總額對不上。這是**我們自己的演算法出錯**，不是使用者的錯，
        # 所以回 500 而不是 422——不該讓團長以為是他填錯了
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"拆帳結果驗證失敗，已取消這次計算：{exc}",
        ) from exc

    # 四段金額的驗證 calculate_split 沒有做（它只驗總額），這裡補上
    for result in results:
        try:
            split_service.verify_amount_breakdown(result)
        except SplitInvariantError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"拆帳明細驗證失敗，已取消這次計算：{exc}",
            ) from exc

    _ensure_payments_untouched(db, _existing_splits(db, group.id))
    _clear_splits(db, group.id)

    for result in results:
        db.add(
            Split(
                group_member_id=result.group_member_id,
                meal_amount_int=result.meal_amount_int,
                delivery_share_int=result.delivery_share_int,
                service_fee_share_int=result.service_fee_share_int,
                discount_share_int=result.discount_share_int,
                remainder_adjustment_int=result.remainder_adjustment_int,
                final_amount_int=result.final_amount_int,
            )
        )
    db.flush()
    _create_payments(db, group.id)
    db.commit()

    return _split_board(db, group)


@router.get("/split", response_model=SplitBoardRead)
def read_split_board(db: DbSession, group: LeaderGroup) -> SplitBoardRead:
    """團長檢視拆帳結果（畫面 7）。還沒算過就 404。"""
    return _split_board(db, group)


# ---------------------------------------------------------------------------
# 團員：我要付多少（UC-10、FR-17、EB-4）
# ---------------------------------------------------------------------------


@router.get("/split/mine", response_model=MySplitRead)
def read_my_split(
    db: DbSession,
    group: Annotated[Group, Depends(get_group_or_404)],
    actor: Annotated[ActorRead, Depends(get_current_actor)],
) -> MySplitRead:
    """團員看自己要付多少，含四段明細（UC-10、EB-4）。

    刻意**只回自己那一筆**，不回整份名單（NFR-06 權限隔離）。
    團員知道自己付多少就夠了，別人付多少不關他的事——
    而且那份名單裡有其他人的姓名與消費金額。
    """
    member = require_membership(db, actor, group)

    split = db.scalar(select(Split).where(Split.group_member_id == member.id))
    if split is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="團長還沒算好這次的拆帳，等一下再看",
        )

    # 有 split 就一定有 invoice：算拆帳必須先有帳單，而改帳單會把拆帳清掉，
    # 系統也沒有「刪掉帳單」這個操作。這裡用 assert 而不是回一個 404，
    # 是因為那個 404 永遠不會發生——寫出來反而會讓人以為它是一種正常狀態
    invoice = _get_invoice(db, group.id)
    assert invoice is not None

    participant_count = db.scalar(
        select(func.count())
        .select_from(Split)
        .join(GroupMember, GroupMember.id == Split.group_member_id)
        .where(GroupMember.group_id == group.id)
    )

    payment = db.scalar(select(Payment).where(Payment.split_id == split.id))

    return MySplitRead(
        split=_to_split_read(split, member),
        group_name=group.name,
        store_name=group.store_name,
        invoice_total_amount_int=invoice.total_amount_int,
        participant_count=participant_count or 0,
        payment=(
            None
            if payment is None
            else MyPaymentRead(
                transfer_note_code=payment.transfer_note_code,
                status=payment.status,
                reported_account_last5=payment.reported_account_last5,
                marked_paid_at=payment.marked_paid_at,
            )
        ),
        payment_account=group.payment_account,
    )
