export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, detail: unknown) {
    super(getErrorMessage(detail, status));
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  memberToken?: string;
}

function getErrorMessage(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (!item || typeof item !== 'object') return '';
        const error = item as { loc?: unknown[]; msg?: unknown };
        const location = Array.isArray(error.loc)
          ? error.loc.filter((part) => part !== 'body').join('.')
          : '';
        return [location, error.msg].filter(Boolean).join(': ');
      })
      .filter(Boolean)
      .join('; ') || `Request failed (${status})`;
  }
  return `Request failed (${status})`;
}

export async function request<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { body, memberToken, headers: inputHeaders, ...init } = options;
  const headers = new Headers(inputHeaders);
  const isFormData = body instanceof FormData;
  headers.set('Accept', 'application/json');
  if (body !== undefined && !isFormData) {
    headers.set('Content-Type', 'application/json');
  }
  if (memberToken) headers.set('X-Member-Token', memberToken);

  const response = await fetch(path, {
    ...init,
    headers,
    credentials: 'same-origin',
    ...(body === undefined
      ? {}
      : { body: isFormData ? body : JSON.stringify(body) }),
  });

  if (response.status === 204) return undefined as T;

  const contentType = response.headers.get('content-type') ?? '';
  const payload: unknown = contentType.includes('application/json')
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload
        ? payload.detail
        : payload;
    throw new ApiError(response.status, detail);
  }

  return payload as T;
}
