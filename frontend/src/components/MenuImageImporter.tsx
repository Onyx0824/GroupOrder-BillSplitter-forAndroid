import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import {
  confirmMenu,
  recognizeMenu,
  type MenuRead,
  type MenuRecognitionRead,
} from '../api/menu';
import { prepareMenuImage, replaceObjectUrl } from '../utils/menuImage';

export interface MenuImageImporterProps {
  groupId: number;
  isZh: boolean;
  onConfirmed: (menu: MenuRead) => void;
}

interface CandidateRow {
  key: number;
  name: string;
  priceText: string;
  sourceText: string;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function toCandidateRows(
  result: MenuRecognitionRead,
  nextKey: () => number,
): CandidateRow[] {
  return result.items.map((item) => ({
    key: nextKey(),
    name: item.name,
    priceText: item.price_int == null ? '' : String(item.price_int),
    sourceText: item.source_text,
  }));
}

export function MenuImageImporter({
  groupId,
  isZh,
  onConfirmed,
}: MenuImageImporterProps) {
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<CandidateRow[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [unresolvedTexts, setUnresolvedTexts] = useState<string[]>([]);
  const [isPreparing, setIsPreparing] = useState(false);
  const [isRecognizing, setIsRecognizing] = useState(false);
  const [isConfirming, setIsConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const previewRef = useRef<string | null>(null);
  const nextKeyRef = useRef(1);
  const recognitionPendingRef = useRef(false);
  const confirmationPendingRef = useRef(false);

  useEffect(
    () => () => {
      if (previewRef.current) URL.revokeObjectURL?.(previewRef.current);
    },
    [],
  );

  const nextKey = () => nextKeyRef.current++;

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    setIsPreparing(true);
    setError(null);
    try {
      const prepared = await prepareMenuImage(file);
      const nextPreview = replaceObjectUrl(previewRef.current, prepared);
      previewRef.current = nextPreview;
      setPreviewUrl(nextPreview);
      setSelectedImage(prepared);
    } catch (cause) {
      setError(
        errorMessage(
          cause,
          isZh ? '無法處理菜單圖片' : 'Unable to prepare the menu image',
        ),
      );
    } finally {
      setIsPreparing(false);
    }
  };

  const handleRecognize = async () => {
    if (!selectedImage || recognitionPendingRef.current) return;
    recognitionPendingRef.current = true;
    setIsRecognizing(true);
    setError(null);
    try {
      const result = await recognizeMenu(groupId, selectedImage);
      setCandidates(toCandidateRows(result, nextKey));
      setWarnings(result.warnings);
      setUnresolvedTexts(result.unresolved_texts);
    } catch (cause) {
      setError(
        errorMessage(
          cause,
          isZh ? '菜單辨識失敗，仍可手動輸入' : 'Recognition failed; manual entry remains available',
        ),
      );
    } finally {
      recognitionPendingRef.current = false;
      setIsRecognizing(false);
    }
  };

  const updateCandidate = (
    key: number,
    field: 'name' | 'priceText',
    value: string,
  ) => {
    setCandidates((current) =>
      current.map((candidate) =>
        candidate.key === key ? { ...candidate, [field]: value } : candidate,
      ),
    );
  };

  const parsedItems = candidates.map((candidate) => {
    const price = /^\d+$/.test(candidate.priceText.trim())
      ? Number(candidate.priceText)
      : Number.NaN;
    return {
      name: candidate.name.trim(),
      price_int: price,
      valid:
        candidate.name.trim().length > 0 &&
        Number.isSafeInteger(price) &&
        price >= 0,
    };
  });
  const normalizedNameCounts = candidates.reduce((counts, candidate) => {
    const normalizedName = candidate.name.trim().replace(/\s+/g, ' ').toLocaleLowerCase();
    if (normalizedName) {
      counts.set(normalizedName, (counts.get(normalizedName) ?? 0) + 1);
    }
    return counts;
  }, new Map<string, number>());
  const duplicateCandidateKeys = new Set(
    candidates
      .filter((candidate) => {
        const normalizedName = candidate.name.trim().replace(/\s+/g, ' ').toLocaleLowerCase();
        return normalizedName !== '' && (normalizedNameCounts.get(normalizedName) ?? 0) > 1;
      })
      .map((candidate) => candidate.key),
  );
  const invalidItemCount = parsedItems.filter(
    (item, index) => !item.valid || duplicateCandidateKeys.has(candidates[index].key),
  ).length;
  const canConfirm = candidates.length > 0 && invalidItemCount === 0;

  const handleConfirm = async () => {
    if (!canConfirm || confirmationPendingRef.current) return;
    confirmationPendingRef.current = true;
    setIsConfirming(true);
    setError(null);
    try {
      const menu = await confirmMenu(groupId, {
        source: 'PHOTO',
        items: parsedItems.map(({ name, price_int }) => ({ name, price_int })),
      });
      onConfirmed(menu);
    } catch (cause) {
      setError(
        errorMessage(
          cause,
          isZh ? '確認菜單失敗，請稍後再試' : 'Failed to confirm the menu',
        ),
      );
    } finally {
      confirmationPendingRef.current = false;
      setIsConfirming(false);
    }
  };

  return (
    <section className="menu-image-importer" aria-label={isZh ? '圖片辨識菜單' : 'Menu image recognition'}>
      <div className="scan-upload-group">
        <label className="btn-primary upload-label" htmlFor="menu-image-upload">
          {isZh ? '選擇菜單圖片' : 'Choose image'}
        </label>
        <input
          id="menu-image-upload"
          className="visually-hidden"
          type="file"
          accept="image/*"
          onChange={handleFileChange}
          disabled={isPreparing || isRecognizing || isConfirming}
        />
        <label className="btn-primary upload-label" htmlFor="menu-image-camera">
          {isZh ? '拍攝菜單' : 'Take photo'}
        </label>
        <input
          id="menu-image-camera"
          className="visually-hidden"
          type="file"
          accept="image/*"
          capture="environment"
          onChange={handleFileChange}
          disabled={isPreparing || isRecognizing || isConfirming}
        />
      </div>

      {previewUrl && (
        <img
          className="menu-image-preview"
          src={previewUrl}
          alt={isZh ? '菜單圖片預覽' : 'Menu image preview'}
        />
      )}

      {isPreparing && <p role="status">{isZh ? '正在處理圖片…' : 'Preparing image…'}</p>}
      {isRecognizing && <p role="status">{isZh ? '正在辨識菜單…' : 'Recognizing menu…'}</p>}
      {isConfirming && <p role="status">{isZh ? '正在確認菜單…' : 'Confirming menu…'}</p>}
      {error && <p role="alert" className="warning-text">{error}</p>}

      {selectedImage && (
        <button
          type="button"
          className="btn-primary"
          onClick={handleRecognize}
          disabled={isPreparing || isRecognizing || isConfirming}
        >
          {isRecognizing
            ? (isZh ? '辨識中…' : 'Recognizing…')
            : (isZh ? '開始辨識' : 'Start recognition')}
        </button>
      )}

      {(warnings.length > 0 || unresolvedTexts.length > 0) && (
        <aside className="menu-import-notes">
          {[...warnings, ...unresolvedTexts].map((note, index) => (
            <p key={`${index}-${note}`} className="warning-text">{note}</p>
          ))}
        </aside>
      )}

      {candidates.length > 0 && (
        <div className="menu-import-editor">
          {candidates.map((candidate, index) => {
            const priceIsValid = /^\d+$/.test(candidate.priceText.trim()) &&
              Number.isSafeInteger(Number(candidate.priceText)) &&
              Number(candidate.priceText) >= 0;
            return (
              <div className="menu-import-row" key={candidate.key}>
                <label>
                  <span>{isZh ? `品項 ${index + 1}` : `Item ${index + 1}`}</span>
                  <input
                    className="input-control"
                    aria-label={isZh ? `品項名稱 ${index + 1}` : `Item name ${index + 1}`}
                    value={candidate.name}
                    onChange={(event) => updateCandidate(candidate.key, 'name', event.target.value)}
                  />
                </label>
                <label>
                  <span>{isZh ? '價格' : 'Price'}</span>
                  <input
                    className="input-control"
                    aria-label={isZh ? `價格 ${index + 1}` : `Price ${index + 1}`}
                    inputMode="numeric"
                    value={candidate.priceText}
                    onChange={(event) => updateCandidate(candidate.key, 'priceText', event.target.value)}
                  />
                </label>
                {!priceIsValid && (
                  <p className="warning-text">
                    {isZh ? '請填入有效價格' : 'Price required'}
                  </p>
                )}
                {duplicateCandidateKeys.has(candidate.key) && (
                  <p className="warning-text">
                    {isZh
                      ? '品項名稱重複，請加入尺寸或其他區別'
                      : 'Duplicate item name; add a size or other distinction'}
                  </p>
                )}
                {candidate.sourceText && (
                  <small className="menu-import-source">{candidate.sourceText}</small>
                )}
                <button
                  type="button"
                  className="btn-secondary"
                  aria-label={isZh ? `移除品項 ${index + 1}` : `Remove item ${index + 1}`}
                  onClick={() => setCandidates((current) => current.filter((item) => item.key !== candidate.key))}
                >
                  {isZh ? '移除' : `Remove item ${index + 1}`}
                </button>
              </div>
            );
          })}

          <div className="menu-import-actions">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setCandidates((current) => [
                ...current,
                { key: nextKey(), name: '', priceText: '', sourceText: '' },
              ])}
            >
              {isZh ? '新增一列' : 'Add row'}
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={handleConfirm}
              disabled={!canConfirm || isConfirming || isRecognizing}
            >
              {isConfirming
                ? (isZh ? '確認中…' : 'Confirming…')
                : (isZh ? '確認菜單' : 'Confirm menu')}
            </button>
          </div>
          {invalidItemCount > 0 && (
            <p className="menu-confirm-disabled-reason" role="status">
              {isZh
                ? `尚有 ${invalidItemCount} 個品項需要補齊名稱或整數價格，修正後才能確認菜單。`
                : `Correct ${invalidItemCount} item${invalidItemCount === 1 ? '' : 's'} before confirming.`}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
