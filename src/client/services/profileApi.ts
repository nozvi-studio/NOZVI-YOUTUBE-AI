import type { ProfileApiError, UserProfile } from "../types/api.ts";
import { ApiHttpError, requestAuthorizedJson } from "./httpClient.ts";

export interface IProfileApi {
  getMe(accessToken: string): Promise<UserProfile>;
}

export class ProfileHttpError extends ApiHttpError implements ProfileApiError {
  constructor(status: number, detail: string) {
    super(status, detail, "ProfileHttpError");
  }
}

export class HttpProfileApi implements IProfileApi {
  async getMe(accessToken: string): Promise<UserProfile> {
    if (!accessToken) {
      throw new ProfileHttpError(401, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.");
    }

    try {
      return await requestAuthorizedJson<UserProfile>(
        "/api/v1/auth/me",
        accessToken,
        { method: "GET" },
        "Không thể tải thông tin hồ sơ người dùng."
      );
    } catch (err) {
      if (err instanceof ApiHttpError) {
        throw new ProfileHttpError(err.status, err.detail);
      }
      throw err;
    }
  }
}

export const profileApi = new HttpProfileApi();
