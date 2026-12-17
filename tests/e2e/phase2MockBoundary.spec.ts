import { expect, test } from "@playwright/test";
import { installApiRouteHarness } from "./helpers/routeHarness.ts";

const EMOJI_REGEX =
  /[\u{1F300}-\u{1F6FF}\u{1F900}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u;

async function signInViaStandardForm(
  page: import("@playwright/test").Page,
  email: string,
  password = "test-password"
) {
  await page.getByLabel("Địa chỉ Email").fill(email);
  await page.getByLabel("Mật khẩu").fill(password);
  await page.getByRole("button", { name: "Đăng nhập hệ thống" }).click();
}

test.describe("Phase 2 Auth & Shell E2E (Playwright page.route)", () => {
  test.beforeEach(async ({ page }) => {
    await installApiRouteHarness(page);
  });

  test("LoginView stays clean without unrequested preview buttons and has zero console errors", async ({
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

    await page.goto("/");

    await expect(page.getByRole("heading", { name: "NOZVI Studio" })).toBeVisible();
    await expect(page.getByLabel("Địa chỉ Email")).toBeVisible();
    await expect(page.getByLabel("Mật khẩu")).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Đăng nhập hệ thống" })
    ).toBeVisible();

    await expect(
      page.getByText("Chế độ xem trước giao diện cục bộ")
    ).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Quản trị viên" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Giả lập 403" })).toHaveCount(0);

    const bodyText = await page.locator("body").innerText();
    expect(EMOJI_REGEX.test(bodyText)).toBe(false);
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("Admin login via form renders pure CSS UserAvatar, role badge, workspace navigation, and logout", async ({
    page,
  }) => {
    await page.goto("/");
    await signInViaStandardForm(page, "admin@nozvi.studio");

    const sidebar = page.locator("aside");
    await expect(sidebar).toBeVisible();
    await expect(sidebar.getByText("Nguyễn Minh Anh")).toBeVisible();
    await expect(sidebar.getByText("admin@nozvi.studio")).toBeVisible();
    await expect(sidebar.getByText("Quản trị viên")).toBeVisible();

    const avatar = sidebar.getByRole("img", {
      name: "Ảnh đại diện của Nguyễn Minh Anh",
    });
    await expect(avatar).toBeVisible();
    await expect(avatar).toHaveText("NA");
    await expect(sidebar.locator("img")).toHaveCount(0);

    await expect(sidebar.getByText("Phase 1 Scaffold")).toHaveCount(0);
    await expect(sidebar.getByText("dev@nozvi.studio")).toHaveCount(0);

    await sidebar.getByRole("button", { name: /TransVoice Pipeline/i }).click();
    await expect(
      page.getByRole("heading", { name: "TransVoice Pipeline" })
    ).toBeVisible();
    await expect(page.getByText("1. Phụ đề SRT")).toBeVisible();
    await expect(page.getByText("Kéo thả file video MP4 vào đây")).toBeVisible();
    await expect(page.getByText("Khung Giao Diện Shell")).toHaveCount(0);
    await expect(page.getByText("Mock AuthService")).toHaveCount(0);

    await sidebar.getByRole("button", { name: /Kênh & Script Velocity/i }).click();
    await expect(page.locator("#main-workspace")).toBeVisible();

    await sidebar.getByRole("button", { name: "Đăng xuất" }).click();
    await expect(page.getByText("Xác nhận đăng xuất")).toBeVisible();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Đăng xuất" })
      .click();

    await expect(
      page.getByRole("button", { name: "Đăng nhập hệ thống" })
    ).toBeVisible();
    await expect(page.getByText("Đã đăng xuất khỏi hệ thống.")).toBeVisible();
  });

  test("Member login via form renders deterministic TB avatar and member role badge", async ({
    page,
  }) => {
    await page.goto("/");
    await signInViaStandardForm(page, "member@nozvi.studio");

    const sidebar = page.locator("aside");
    await expect(sidebar.getByText("Trần Quốc Bảo")).toBeVisible();
    await expect(sidebar.getByText("member@nozvi.studio")).toBeVisible();
    await expect(sidebar.getByText("Thành viên")).toBeVisible();

    const avatar = sidebar.getByRole("img", {
      name: "Ảnh đại diện của Trần Quốc Bảo",
    });
    await expect(avatar).toHaveText("TB");
  });

  test("Loading Skeleton appears while profile is resolving then displays profile", async ({
    page,
  }) => {
    await page.goto("/");
    await signInViaStandardForm(page, "loading@nozvi.studio");

    const skeleton = page.getByLabel("Đang tải thông tin người dùng");
    await expect(skeleton).toBeVisible();

    await expect(page.locator("aside").getByText("Trần Quốc Bảo")).toBeVisible({
      timeout: 5000,
    });
    await expect(skeleton).toHaveCount(0);
  });

  test("403 Forbidden auto-logs out to LoginView with Vietnamese error banner", async ({
    page,
  }) => {
    await page.goto("/");
    await signInViaStandardForm(page, "inactive@nozvi.studio");

    const expectedMsg =
      "Tài khoản của bạn chưa được kích hoạt hoặc đã bị vô hiệu hóa. Vui lòng liên hệ Quản trị viên.";

    await expect(page.getByRole("alert")).toContainText(expectedMsg);
    await expect(
      page.getByRole("button", { name: "Đăng nhập hệ thống" })
    ).toBeVisible();
    await expect(page.locator("aside")).toHaveCount(0);
  });

  test("Issue #13: Login calls /api/v1/auth/me once and gates Drive/TransVoice API and SSE until profile verifies", async ({
    page,
  }) => {
    let authMeRequests = 0;
    let authMeResolved = false;
    const prematureProtectedRequests: string[] = [];
    const postVerifyProtectedRequests: string[] = [];

    page.on("request", (req) => {
      const pathname = new URL(req.url()).pathname;
      if (pathname === "/api/v1/auth/me") {
        authMeRequests += 1;
      } else if (
        pathname.startsWith("/api/v1/drive/") ||
        pathname.startsWith("/api/v1/transvoice/")
      ) {
        if (!authMeResolved) {
          prematureProtectedRequests.push(pathname);
        } else {
          postVerifyProtectedRequests.push(pathname);
        }
      }
    });

    page.on("response", (res) => {
      const pathname = new URL(res.url()).pathname;
      if (pathname === "/api/v1/auth/me" && res.status() === 200) {
        authMeResolved = true;
      }
    });

    await page.goto("/");
    await signInViaStandardForm(page, "loading@nozvi.studio");

    const skeleton = page.getByLabel("Đang tải thông tin người dùng");
    await expect(skeleton).toBeVisible();
    expect(prematureProtectedRequests).toEqual([]);

    await expect(page.locator("aside").getByText("Trần Quốc Bảo")).toBeVisible({
      timeout: 5000,
    });
    await expect(skeleton).toHaveCount(0);

    await expect
      .poll(() => postVerifyProtectedRequests.length, { timeout: 5000 })
      .toBeGreaterThanOrEqual(3);

    expect(authMeRequests).toBe(1);
    expect(prematureProtectedRequests).toEqual([]);
    expect(postVerifyProtectedRequests).toContain("/api/v1/drive/status");
    expect(postVerifyProtectedRequests).toContain("/api/v1/transvoice/batches");
    expect(postVerifyProtectedRequests).toContain("/api/v1/transvoice/events");
  });

  test("Issue #13: 403 Forbidden profile never fires Drive or TransVoice requests", async ({
    page,
  }) => {
    let authMeRequests = 0;
    const protectedRequests: string[] = [];

    page.on("request", (req) => {
      const pathname = new URL(req.url()).pathname;
      if (pathname === "/api/v1/auth/me") {
        authMeRequests += 1;
      } else if (
        pathname.startsWith("/api/v1/drive/") ||
        pathname.startsWith("/api/v1/transvoice/")
      ) {
        protectedRequests.push(pathname);
      }
    });

    await page.goto("/");
    await signInViaStandardForm(page, "inactive@nozvi.studio");

    const expectedMsg =
      "Tài khoản của bạn chưa được kích hoạt hoặc đã bị vô hiệu hóa. Vui lòng liên hệ Quản trị viên.";
    await expect(page.getByRole("alert")).toContainText(expectedMsg);
    await expect(
      page.getByRole("button", { name: "Đăng nhập hệ thống" })
    ).toBeVisible();

    expect(authMeRequests).toBe(1);
    expect(protectedRequests).toEqual([]);
  });
});
