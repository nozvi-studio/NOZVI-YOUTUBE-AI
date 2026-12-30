import { test, expect } from "@playwright/test";
import { installApiRouteHarness } from "./helpers/routeHarness.ts";

test("review a flagged cue before submitting narration from /tts", async ({
  page,
}) => {
  await installApiRouteHarness(page);
  await page.route("**/api/v1/markets?*", (route) =>
    route.fulfill({
      json: [
        {
          id: "market",
          code: "VI",
          name: "Việt Nam",
          targetLanguage: "Tiếng Việt",
          canUse: true,
          ttsSpeakingRate: 1,
          ttsVoiceMale: "Puck",
          ttsVoiceFemale: "Kore",
        },
      ],
    }),
  );
  await page.route("**/api/v1/markets/config", (route) =>
    route.fulfill({ json: { ttsProvider: "omnivoice" } }),
  );
  const batches = [
    {
      id: "batch",
      status: "completed",
      tasks: [
        {
          id: "video",
          fileName: "Cuộc họp.mp4",
          status: "completed",
          pipelineSteps: ["srt", "translate", "tts"],
          targetMarketId: "market",
          targetMarketIds: ["market"],
          translateStatus: "completed",
          marketTranslations: {
            market: { status: "completed", progressPct: 100 },
          },
        },
      ],
    },
  ];
  await page.route("**/api/v1/transvoice/batches?*", (route) =>
    route.fulfill({ json: batches }),
  );
  await page.route("**/api/v1/transvoice/events*", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body: `event: snapshot\ndata: ${JSON.stringify({ type: "snapshot", batches, serverTime: new Date().toISOString() })}\n\n`,
    }),
  );
  const draft = {
    speakerCount: 2,
    speakers: [{ id: 1, start: 0, end: 1000 }, { id: 2, start: 1000, end: 2000 }],
    voices: { "1": "male", "2": "female" },
    lines: [
      {
        group: 0,
        start: 0,
        end: 2000,
        text: "Chào bạn",
        original: "Hello",
        speaker: 1,
        warnings: ["Nhiều người nói trong đoạn này"],
        confirmed: false,
      },
    ],
  };
  let submitted = false;
  await page.route("**/api/v1/tts/video/market", async (route) => {
    if (route.request().method() === "PUT") {
      const payload = route.request().postDataJSON();
      expect(payload.voices).toEqual({ "1": "male", "2": "female" });
      expect(payload.lines[0].speaker).toBe(2);
      expect(payload.lines[0].confirmed).toBe(true);
      submitted = payload.generate;
    }
    await route.fulfill({
      json: { state: submitted ? "queued" : "review", version: 2, draft },
    });
  });
  await page.goto("/");
  await page.getByLabel("Địa chỉ Email").fill("member@nozvi.studio");
  await page.getByLabel("Mật khẩu").fill("test-password");
  await page.getByRole("button", { name: "Đăng nhập hệ thống" }).click();
  await expect(page.locator("aside")).toBeVisible();
  await page.goto("/tts");
  await page
    .getByRole("button", { name: "Xem chi tiết Cuộc họp.mp4" })
    .click();
  const dialog = page.getByRole("dialog");
  const generate = dialog.getByRole("button", { name: "Tạo giọng đọc" });
  await expect(generate).toBeDisabled();
  await dialog.getByLabel("Chọn giọng đọc câu 1").selectOption("2");
  await expect(generate).toBeDisabled();
  await dialog.getByLabel("Đã nghe và xác nhận").check();
  await generate.click();
  await expect(dialog.getByText("Đang tạo bản đọc TTS…")).toBeVisible();
  expect(submitted).toBe(true);
});
