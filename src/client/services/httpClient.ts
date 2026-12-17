export class ApiHttpError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string, name = "ApiHttpError") {
    super(detail);
    this.name = name;
    this.status = status;
    this.detail = detail;
  }
}

export async function parseErrorDetail(
  response: Response,
  fallbackMessage: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail.trim();
    }
  } catch {
    // Ignore non-JSON error payloads
  }
  return fallbackMessage;
}

export function buildAuthorizedHeaders(
  accessToken: string,
  extraHeaders?: HeadersInit,
  includeJsonContentType = false
): Record<string, string> {
  const normalizedExtra: Record<string, string> = {};
  if (extraHeaders instanceof Headers) {
    extraHeaders.forEach((value, key) => {
      normalizedExtra[key] = value;
    });
  } else if (Array.isArray(extraHeaders)) {
    for (const [key, value] of extraHeaders) {
      normalizedExtra[key] = value;
    }
  } else if (extraHeaders) {
    Object.assign(normalizedExtra, extraHeaders);
  }

  return {
    Accept: "application/json",
    ...(includeJsonContentType ? { "Content-Type": "application/json" } : {}),
    ...normalizedExtra,
    Authorization: `Bearer ${accessToken}`,
  };
}

export async function requestAuthorizedJson<T>(
  url: string,
  accessToken: string,
  init: RequestInit = {},
  fallbackError = "Không thể kết nối tới máy chủ xử lý. Vui lòng thử lại."
): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: buildAuthorizedHeaders(
      accessToken,
      init.headers,
      Boolean(init.body)
    ),
  });

  if (!response.ok) {
    const detail = await parseErrorDetail(response, fallbackError);
    throw new ApiHttpError(response.status, detail);
  }

  return (await response.json()) as T;
}
