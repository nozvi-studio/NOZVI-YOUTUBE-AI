import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

test("getInitials handles multi-word Vietnamese names, single names, and email fallback", async () => {
  const { getInitials } = await import("../../src/client/utils/avatarUtils.ts");

  assert.equal(getInitials("Nguyễn Minh Anh", "anh@nozvi.studio"), "NA");
  assert.equal(getInitials("Trần Quốc Bảo", "bao@nozvi.studio"), "TB");
  assert.equal(getInitials("Bảo", "bao@nozvi.studio"), "BẢ");
  assert.equal(getInitials("An", "an@nozvi.studio"), "AN");
  assert.equal(getInitials("", "member@nozvi.studio"), "ME");
  assert.equal(getInitials("   ", ""), "ND");
});

test("getDeterministicAvatarColors returns consistent Art Bible palette pairs", async () => {
  const { AVATAR_COLOR_PALETTE, getDeterministicAvatarColors } = await import(
    "../../src/client/utils/avatarUtils.ts"
  );

  assert.equal(AVATAR_COLOR_PALETTE.length, 6);

  const first = getDeterministicAvatarColors("admin@nozvi.studio");
  const second = getDeterministicAvatarColors("admin@nozvi.studio");
  const caseInsensitive = getDeterministicAvatarColors("  ADMIN@NOZVI.STUDIO ");

  assert.deepEqual(first, second);
  assert.deepEqual(first, caseInsensitive);
  assert.ok(
    AVATAR_COLOR_PALETTE.some((item) => item.id === first.id),
    "Returned color pair must come from Art Bible palette"
  );

  const userAvatarSrc = fs.readFileSync(
    path.resolve("src/client/components/ui/UserAvatar.tsx"),
    "utf-8"
  );
  assert.doesNotMatch(userAvatarSrc, /<img\b/i, "UserAvatar must be 100% pure CSS without <img>");
  assert.match(userAvatarSrc, /aria-label/);
});
