import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

test("Fake Auth boundary handles validation, admin/member profiles, and signOut cleanly", async () => {
  const { createFakeAuthBoundary } = await import(
    "./fakes/fakeProfileApi.ts"
  );
  const { authService, profileApi, setScenario } = createFakeAuthBoundary("admin", 10);

  await assert.rejects(
    async () => {
      await authService.signIn({ email: "", password: "" });
    },
    { message: "Vui lòng nhập đầy đủ email và mật khẩu." }
  );

  await assert.rejects(
    async () => {
      await authService.signIn({ email: "invalid-email", password: "secret" });
    },
    { message: "Định dạng email không hợp lệ." }
  );

  const session = await authService.signIn({
    email: "admin@nozvi.studio",
    password: "preview-password",
  });
  assert.equal(session.email, "admin@nozvi.studio");
  assert.ok(session.accessToken);

  const adminProfile = await profileApi.getMe(session.accessToken);
  assert.equal(adminProfile.role, "admin");
  assert.equal(adminProfile.isActive, true);

  setScenario("member");
  const memberProfile = await profileApi.getMe(session.accessToken);
  assert.equal(memberProfile.role, "member");

  await authService.signOut();
  assert.equal(await authService.getCurrentSession(), null);
});

test("Phase 2 UI components exist, use Vietnamese labels, and comply with Zero Emoji rule", () => {
  const componentPaths = [
    "src/client/types/api.ts",
    "src/client/services/authService.ts",
    "src/client/services/httpClient.ts",
    "src/client/services/profileApi.ts",
    "src/client/services/authLifecycle.ts",
    "src/client/utils/avatarUtils.ts",
    "src/client/utils/transvoiceHelpers.ts",
    "src/client/components/ui/UserAvatar.tsx",
    "src/client/contexts/AuthContext.tsx",
    "src/client/features/auth/components/LoginView.tsx",
    "src/client/components/layout/DashboardLayout.tsx",
    "src/client/components/layout/Sidebar.tsx",
    "src/client/features/research/components/ChannelResearchWorkspace.tsx",
    "src/client/features/transvoice/components/TransVoiceWorkspace.tsx",
    "src/client/features/transvoice/components/transVoiceWorkspace/PipelineStepper.tsx",
    "src/client/features/transvoice/hooks/useTaskPipelineActions.ts",
    "src/client/components/common/DriveConnectionBar.tsx",
    "src/client/features/transvoice/components/BatchIntakePanel.tsx",
    "src/client/features/transvoice/components/IntakeSourceCards.tsx",
    "src/client/features/transvoice/components/StagedVideoList.tsx",
    "src/client/features/transvoice/components/BatchQueueTable.tsx",
    "src/client/features/transvoice/components/StageStatusBadge.tsx",
    "src/client/features/transvoice/components/StageProgressBar.tsx",
    "src/client/features/transvoice/components/DriveFolderLinkButton.tsx",
    "src/client/features/markets/components/MarketsWorkspace.tsx",
    "src/client/features/logs/components/SystemLogsWorkspace.tsx",
    "src/client/components/common/ConfirmModal.tsx",
    "src/client/components/common/ToastFeedback.tsx",
    "src/client/App.tsx",
  ];

  const emojiRegex =
    /[\u{1F300}-\u{1F6FF}\u{1F900}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u;

  for (const relPath of componentPaths) {
    const fullPath = path.resolve(relPath);
    assert.ok(fs.existsSync(fullPath), `File ${relPath} must exist`);
    const content = fs.readFileSync(fullPath, "utf-8");
    assert.equal(
      emojiRegex.test(content),
      false,
      `File ${relPath} must strictly contain zero emojis`
    );
  }

  const loginContent = fs.readFileSync(
    path.resolve("src/client/features/auth/components/LoginView.tsx"),
    "utf-8"
  );
  assert.match(loginContent, /NOZVI Studio/);
  assert.match(loginContent, /Ghi nhớ đăng nhập/);
  assert.match(loginContent, /Đăng nhập hệ thống/);
  assert.match(loginContent, /Địa chỉ Email/);

  const sidebarContent = fs.readFileSync(
    path.resolve("src/client/components/layout/Sidebar.tsx"),
    "utf-8"
  );
  assert.match(sidebarContent, /Kênh & Script Velocity/);
  assert.match(sidebarContent, /TransVoice Pipeline/);
  assert.match(sidebarContent, /Thị trường/);
  assert.match(sidebarContent, /Nhật ký/);
  assert.match(sidebarContent, /Đăng xuất/);
  assert.match(sidebarContent, /UserAvatar/);

  const transVoiceContent = [
    "src/client/features/transvoice/components/TransVoiceWorkspace.tsx",
    "src/client/features/transvoice/components/transVoiceWorkspace/PipelineStepper.tsx",
    "src/client/features/transvoice/hooks/useTaskPipelineActions.ts",
    "src/client/components/common/DriveConnectionBar.tsx",
    "src/client/features/transvoice/components/BatchIntakePanel.tsx",
    "src/client/features/transvoice/components/IntakeSourceCards.tsx",
    "src/client/features/transvoice/components/StagedVideoList.tsx",
    "src/client/features/transvoice/components/BatchQueueTable.tsx",
    "src/client/features/transvoice/components/StageStatusBadge.tsx",
    "src/client/features/transvoice/components/StageProgressBar.tsx",
    "src/client/features/transvoice/components/DriveFolderLinkButton.tsx",
  ]
    .map((rel) => fs.readFileSync(path.resolve(rel), "utf-8"))
    .join("\n");
  assert.match(transVoiceContent, /1\. Phụ đề SRT/);
  assert.match(transVoiceContent, /4\. Render Video/);
  assert.doesNotMatch(transVoiceContent, /5\. Kênh YouTube/);
  assert.doesNotMatch(transVoiceContent, /6\. Thị trường/);
  assert.doesNotMatch(transVoiceContent, /7\. Nhật ký/);
  assert.match(transVoiceContent, /Kéo thả file video MP4 vào đây/);
  assert.match(transVoiceContent, /Chọn file từ Google Drive/);
  assert.match(transVoiceContent, /Tải phụ đề SRT/);
  assert.doesNotMatch(transVoiceContent, /Chọn folder đích/);
  assert.doesNotMatch(transVoiceContent, /Nhập đường dẫn Google Drive/);
  assert.doesNotMatch(transVoiceContent, /https:\/\/drive\.google\.com\/file\/d/);

  const modalContent = fs.readFileSync(
    path.resolve("src/client/components/common/ConfirmModal.tsx"),
    "utf-8"
  );
  assert.match(modalContent, /confirm-modal-title/);
  assert.match(modalContent, /Xác nhận/);
  assert.match(modalContent, /Hủy bỏ/);
});
