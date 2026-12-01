const DEFAULT_MAX_EDGE = 1600;
const DEFAULT_JPEG_QUALITY = 0.85;

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('無法讀取菜單圖片'));
    image.src = url;
  });
}

function canvasToJpeg(
  canvas: HTMLCanvasElement,
  quality: number,
): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (blob) resolve(blob);
        else reject(new Error('無法處理菜單圖片'));
      },
      'image/jpeg',
      quality,
    );
  });
}

export async function prepareMenuImage(
  file: File,
  maxEdge = DEFAULT_MAX_EDGE,
  quality = DEFAULT_JPEG_QUALITY,
): Promise<File> {
  const loadingUrl = URL.createObjectURL(file);

  try {
    const image = await loadImage(loadingUrl);
    const longestEdge = Math.max(image.naturalWidth, image.naturalHeight);
    if (longestEdge <= 0) throw new Error('無法讀取菜單圖片');

    const scale = Math.min(1, maxEdge / longestEdge);
    const width = Math.max(1, Math.round(image.naturalWidth * scale));
    const height = Math.max(1, Math.round(image.naturalHeight * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;

    const context = canvas.getContext('2d');
    if (!context) throw new Error('無法處理菜單圖片');
    context.drawImage(image, 0, 0, width, height);

    const jpeg = await canvasToJpeg(canvas, quality);
    const baseName = file.name.replace(/\.[^.]+$/, '') || 'menu';
    return new File([jpeg], `${baseName}.jpg`, {
      type: 'image/jpeg',
      lastModified: file.lastModified,
    });
  } finally {
    URL.revokeObjectURL(loadingUrl);
  }
}

export function replaceObjectUrl(
  previousUrl: string | null,
  file: Blob,
): string {
  if (previousUrl) URL.revokeObjectURL(previousUrl);
  return URL.createObjectURL(file);
}
