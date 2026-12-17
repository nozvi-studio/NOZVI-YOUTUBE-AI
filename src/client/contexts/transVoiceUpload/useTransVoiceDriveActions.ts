import { useCallback } from "react";
import type { Dispatch, SetStateAction } from "react";
import type { useAuth } from "../AuthContext.tsx";
import type {
  DriveConnectionStatus,
  DriveScanLinkResponse,
  DriveSelectedFolder,
  DriveSelectedVideo,
} from "../../types/transvoice.ts";
import { transVoiceApi } from "../../services/transVoiceApi.ts";
import { googlePickerClient } from "../../services/googlePicker.ts";
import { DEFAULT_DRIVE_STATUS } from "./constants.ts";

type ShowToast = ReturnType<typeof useAuth>["showToast"];

interface UseTransVoiceDriveActionsParams {
  getAccessToken: () => Promise<string | null>;
  handleApiFailure: (
    err: unknown,
    fallbackMessage: string,
    options?: { markDriveRevokedOn409?: boolean }
  ) => void;
  showToast: ShowToast;
  setIsDriveLoading: Dispatch<SetStateAction<boolean>>;
  setNotice: Dispatch<SetStateAction<string | null>>;
  setDriveStatus: Dispatch<SetStateAction<DriveConnectionStatus>>;
}

export function useTransVoiceDriveActions({
  getAccessToken,
  handleApiFailure,
  showToast,
  setIsDriveLoading,
  setNotice,
  setDriveStatus,
}: UseTransVoiceDriveActionsParams) {
  const connectDrive = useCallback(async () => {
    const token = await getAccessToken();
    if (!token) return;

    setIsDriveLoading(true);
    setNotice(null);
    try {
      const { authUrl } = await transVoiceApi.startDriveOAuth(token);
      if (authUrl) {
        window.location.assign(authUrl);
        return;
      }
      const nextStatus = await transVoiceApi.getDriveStatus(token);
      setDriveStatus(nextStatus);
      showToast("Đã kết nối tài khoản Google Drive thành công.", "success");
    } catch (err) {
      handleApiFailure(err, "Không thể kết nối Google Drive.");
    } finally {
      setIsDriveLoading(false);
    }
  }, [getAccessToken, handleApiFailure, showToast]);

  const disconnectDrive = useCallback(async () => {
    const token = await getAccessToken();
    if (!token) return;

    setIsDriveLoading(true);
    setNotice(null);
    try {
      await transVoiceApi.disconnectDrive(token);
      setDriveStatus(DEFAULT_DRIVE_STATUS);
      showToast("Đã ngắt kết nối Google Drive.", "info");
    } catch (err) {
      handleApiFailure(err, "Không thể ngắt kết nối Google Drive.");
    } finally {
      setIsDriveLoading(false);
    }
  }, [getAccessToken, handleApiFailure, showToast]);

  const pickDriveVideos = useCallback(async (): Promise<DriveSelectedVideo[]> => {
    const token = await getAccessToken();
    if (!token) return [];
    setNotice(null);
    try {
      const { accessToken } = await transVoiceApi.getDrivePickerToken(token);
      return await googlePickerClient.pickVideos(accessToken);
    } catch (err) {
      handleApiFailure(err, "Không thể mở danh sách video trên Google Drive.", {
        markDriveRevokedOn409: true,
      });
      return [];
    }
  }, [getAccessToken, handleApiFailure]);

  const scanDriveLink = useCallback(
    async (url: string): Promise<DriveScanLinkResponse | null> => {
      const token = await getAccessToken();
      if (!token) return null;
      setNotice(null);
      try {
        return await transVoiceApi.scanDriveLink(token, url);
      } catch (err) {
        handleApiFailure(
          err,
          "Không thể quét danh sách video từ đường dẫn Google Drive."
        );
        return null;
      }
    },
    [getAccessToken, handleApiFailure]
  );

  const pickDriveOutputFolder =
    useCallback(async (): Promise<DriveSelectedFolder | null> => {
      const token = await getAccessToken();
      if (!token) return null;
      setNotice(null);
      try {
        const { accessToken } = await transVoiceApi.getDrivePickerToken(token);
        return await googlePickerClient.pickOutputFolder(accessToken);
      } catch (err) {
        handleApiFailure(err, "Không thể chọn folder đích trên Google Drive.", {
          markDriveRevokedOn409: true,
        });
        return null;
      }
    }, [getAccessToken, handleApiFailure]);

  return {
    connectDrive,
    disconnectDrive,
    pickDriveVideos,
    scanDriveLink,
    pickDriveOutputFolder,
  };
}
