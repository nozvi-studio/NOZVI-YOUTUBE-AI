import type { LocalDataScanResponse } from "../../../types/transvoice.ts";
import { requestAuthorizedJson } from "../../../services/httpClient.ts";

export async function scanLocalDataFolders(
  accessToken: string
): Promise<LocalDataScanResponse> {
  return requestAuthorizedJson<LocalDataScanResponse>(
    "/api/v1/transvoice/local-data/scan",
    accessToken,
    { method: "POST" },
    "Không thể quét folder dữ liệu trên máy."
  );
}
