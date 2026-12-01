"""匯入所有模型模組，讓 Base.metadata 完整——Alembic autogenerate 依賴這個副作用。
新增模型檔案時，務必在這裡加一行 import，否則 autogenerate 看不到新表。
"""

from app.models.billing import (  # noqa: F401
    Invoice,
    InvoiceItem,
    InvoiceMatch,
    Payment,
    Split,
)
from app.models.core import (  # noqa: F401
    Group,
    GroupMember,
    User,
    UserSession,
)
from app.models.line import (  # noqa: F401
    LineGroupBinding,
    LineLinkAttempt,
    LineMemberLink,
    LineWebhookEvent,
    PendingOrderAction,
)
from app.models.menu import Menu, MenuItem  # noqa: F401
from app.models.order import Order, OrderItem  # noqa: F401
