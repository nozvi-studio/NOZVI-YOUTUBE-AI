import type { DriveConnectionStatus } from "../../types/transvoice.ts";

export const DEFAULT_DRIVE_STATUS: DriveConnectionStatus = {
  connected: false,
  googleEmail: null,
  status: null,
  connectedAt: null,
};
