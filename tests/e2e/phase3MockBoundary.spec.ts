import { expect, test } from "@playwright/test";
import {
  installApiRouteHarness,
  installGooglePickerStub,
} from "./helpers/routeHarness.ts";

const EMOJI_REGEX =
  /[\u{1F300}-\u{1F6FF}\u{1F900}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u;

test.describe("Phase 3 Batch SRT Studio E2E (Real Client + Playwright page.route)", () => {
  test("Completes Drive OAuth redirect, Picker batch stacking, TUS upload across tabs, cancel, retry, and later steps with zero errors", async ({
    page,
  }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];

    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => {
      pageErrors.push(err.message);
    });

    await installGooglePickerStub(page);
    await installApiRouteHarness(page);

    // Step 1: Sign in as Admin and open TransVoice Pipeline Step 1
    await page.goto("/");
    await page.getByLabel("Địa chỉ Email").fill("admin@nozvi.studio");
    await page.getByLabel("Mật khẩu").fill("test-password");
    await page.getByRole("button", { name: "Đăng nhập hệ thống" }).click();

    const sidebar = page.locator("aside");
    await expect(sidebar.getByText("Nguyễn Minh Anh")).toBeVisible();
    await sidebar.getByRole("button", { name: /TransVoice Pipeline/i }).click();
    await expect(
      page.getByRole("heading", { name: "TransVoice Pipeline" })
    ).toBeVisible();
    await expect(page.getByText("1. Phụ đề SRT")).toBeVisible();
    await expect(page.getByText("Chưa kết nối Google Drive")).toBeVisible();

    // Step 2: Connect Google Drive -> OAuth redirect to /?workspace=transvoice&drive_connected=1 -> clean URL
    await page.getByRole("button", { name: "Kết nối Google Drive" }).click();
    await expect(page.getByText("Đã kết nối Google Drive")).toBeVisible({
      timeout: 5000,
    });
    await expect(page.getByText("editor@nozvi.studio")).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Ngắt kết nối" })
    ).toBeVisible();
    await expect(page).toHaveURL(/\/srt$/);

    // Step 3: Pick 5 Drive videos -> staged rows in the unified table -> submit all
    const pickFromDrive = page.getByRole("button", { name: "Chọn từ Drive" });
    await pickFromDrive.click();
    await expect(page.getByText("5 chuẩn bị gửi")).toBeVisible();
    await page.getByRole("button", { name: "Bắt đầu xử lý (5)" }).click();
    await expect(page.getByText(/chuẩn bị gửi/)).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Danh sách video (5)" })).toBeVisible();
    await expect(page.getByText("Tap_01_Phong_Van_Chuyen_Sau.mp4").first()).toBeVisible();
    await expect(page.getByText("Tap_05_Tong_Hop_Du_Lieu.mp4").first()).toBeVisible();

    // Step 4: A second batch stacks on top of the first one
    await pickFromDrive.click();
    await expect(page.getByText("2 chuẩn bị gửi")).toBeVisible();
    await page.getByRole("button", { name: "Bắt đầu xử lý (2)" }).click();
    await expect(page.getByRole("heading", { name: "Danh sách video (7)" })).toBeVisible();
    await expect(page.getByText("Tap_06_Ky_Nang_Bien_Tap.mp4").first()).toBeVisible();

    // Step 5: Real tus-js-client local upload persists across workspace tab switch
    await page.getByLabel("Tải file video từ máy tính").setInputFiles([
      {
        name: "Local_Studio_01.mp4",
        mimeType: "video/mp4",
        buffer: Buffer.alloc(1024 * 64, 1),
      },
      {
        name: "Local_Studio_02.mp4",
        mimeType: "video/mp4",
        buffer: Buffer.alloc(1024 * 64, 2),
      },
    ]);
    await expect(page.getByText("2 chuẩn bị gửi")).toBeVisible();
    await page.getByRole("button", { name: "Bắt đầu xử lý (2)" }).click();
    await expect(page.getByRole("heading", { name: "Danh sách video (9)" })).toBeVisible();

    await sidebar.getByRole("button", { name: /Kênh & Script Velocity/i }).click();
    await expect(page.locator("#main-workspace")).toBeVisible();
    await page.waitForTimeout(1000);
    await sidebar.getByRole("button", { name: /TransVoice Pipeline/i }).click();
    await expect(page.getByRole("heading", { name: "Danh sách video (9)" })).toBeVisible();

    const localProgressBar = page.getByRole("progressbar", {
      name: "Tiến độ xử lý Local_Studio_01.mp4",
    });
    await expect(localProgressBar).toBeVisible();
    const persistedPct = Number(
      await localProgressBar.getAttribute("aria-valuenow")
    );
    expect(persistedPct).toBeGreaterThan(10);

    // Step 6: Cancel queued task
    const row5 = page.locator("tr", { hasText: "Tap_05_Tong_Hop_Du_Lieu.mp4" });
    await row5.getByRole("button", { name: /^Hủy/ }).click();
    await expect(row5.getByText("Đã hủy")).toBeVisible();

    // Step 7: Retry failed task -> transitions to completed via SSE
    const row2 = page.locator("tr", { hasText: "Tap_02_Phan_Tich_Kenh.mp4" });
    await expect(row2.getByText("Lỗi", { exact: true })).toBeVisible({
      timeout: 5000,
    });
    await row2.getByRole("button", { name: /^Thử lại/ }).click();
    await expect(row2.getByText("Đã có SRT")).toBeVisible({ timeout: 5000 });

    // Step 8: Completed task exposes its subtitles
    const row1 = page.locator("tr", {
      hasText: "Tap_01_Phong_Van_Chuyen_Sau.mp4",
    });
    await expect(row1.getByText("Đã có SRT")).toBeVisible({ timeout: 5000 });
    await expect(row1.getByRole("button", { name: /^Xem chi tiết/ })).toBeEnabled();

    // Step 9: Steps 2-4, Markets and Logs open with zero emojis + zero errors
    for (const [step, path] of [
      ["2. Dịch thuật", /\/translate$/],
      ["3. Giọng đọc TTS", /\/tts$/],
      ["4. Render Video", /\/render$/],
    ] as const) {
      await page.getByRole("button", { name: step }).click();
      await expect(page).toHaveURL(path);
      await expect(row1).toBeVisible();
    }

    await sidebar.getByRole("button", { name: /Thị trường/i }).click();
    await expect(
      page.getByRole("heading", { name: "Thị trường", exact: true })
    ).toBeVisible();
    await sidebar.getByRole("button", { name: /Nhật ký/i }).click();
    await expect(
      page.getByRole("heading", { name: "Theo dõi công việc" })
    ).toBeVisible();

    const bodyText = await page.locator("body").innerText();
    expect(EMOJI_REGEX.test(bodyText)).toBe(false);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
