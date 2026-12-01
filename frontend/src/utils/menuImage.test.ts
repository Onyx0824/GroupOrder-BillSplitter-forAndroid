import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { prepareMenuImage, replaceObjectUrl } from './menuImage';

let sourceWidth = 3200;
let sourceHeight = 1600;
const drawImage = vi.fn();
const createObjectUrl = vi.fn(() => 'blob:menu-preview');
const revokeObjectUrl = vi.fn();
const encodedCanvases: Array<{ width: number; height: number; type?: string; quality?: number }> = [];

class FakeImage {
  naturalWidth = sourceWidth;
  naturalHeight = sourceHeight;
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;

  set src(_value: string) {
    this.onload?.();
  }
}

describe('menu image preparation', () => {
  beforeEach(() => {
    sourceWidth = 3200;
    sourceHeight = 1600;
    drawImage.mockClear();
    createObjectUrl.mockClear();
    revokeObjectUrl.mockClear();
    encodedCanvases.length = 0;

    vi.stubGlobal('Image', FakeImage);
    vi.stubGlobal('URL', {
      createObjectURL: createObjectUrl,
      revokeObjectURL: revokeObjectUrl,
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      drawImage,
    } as unknown as CanvasRenderingContext2D);
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(function (
      this: HTMLCanvasElement,
      callback: BlobCallback,
      type?: string,
      quality?: number,
    ) {
      encodedCanvases.push({ width: this.width, height: this.height, type, quality });
      callback(new Blob(['jpeg'], { type: 'image/jpeg' }));
    });
  });

  afterEach(() => vi.restoreAllMocks());

  it('shrinks a landscape image to a 1600px longest edge', async () => {
    const input = new File(['source'], 'menu.png', {
      type: 'image/png',
      lastModified: 123,
    });

    const result = await prepareMenuImage(input);

    expect(encodedCanvases).toEqual([
      { width: 1600, height: 800, type: 'image/jpeg', quality: 0.85 },
    ]);
    expect(drawImage).toHaveBeenCalledOnce();
    expect(result.name).toBe('menu.jpg');
    expect(result.type).toBe('image/jpeg');
    expect(result.lastModified).toBe(123);
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:menu-preview');
  });

  it('keeps portrait aspect ratio without upscaling', async () => {
    sourceWidth = 500;
    sourceHeight = 1000;

    await prepareMenuImage(new File(['source'], 'portrait.webp'));

    expect(encodedCanvases[0]).toMatchObject({ width: 500, height: 1000 });
  });

  it('shrinks a portrait image to a 1600px longest edge', async () => {
    sourceWidth = 1600;
    sourceHeight = 3200;

    await prepareMenuImage(new File(['source'], 'portrait.webp'));

    expect(encodedCanvases[0]).toMatchObject({ width: 800, height: 1600 });
  });

  it('rejects with a readable error when canvas encoding fails', async () => {
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(
      (callback: BlobCallback) => callback(null),
    );

    await expect(
      prepareMenuImage(new File(['source'], 'menu.png')),
    ).rejects.toThrow('無法處理菜單圖片');
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:menu-preview');
  });

  it('revokes the previous preview before creating its replacement', () => {
    const next = replaceObjectUrl('blob:old', new Blob(['next']));

    expect(next).toBe('blob:menu-preview');
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:old');
    expect(revokeObjectUrl.mock.invocationCallOrder[0]).toBeLessThan(
      createObjectUrl.mock.invocationCallOrder[0]!,
    );
  });
});
