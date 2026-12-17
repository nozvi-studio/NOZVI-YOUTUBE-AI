import test from "node:test";
import assert from "node:assert/strict";
import {
  parseChannelsInput,
  appendChannelPreset,
  sortVideos,
  selectTopVideos,
  splitTextByHighlight,
  computeScriptStats,
  buildFormattedScriptText,
  buildYouTubeTimestampUrl,
} from "../../src/client/features/research/utils/scriptUtils.ts";
import {
  sanitizeFileSegment,
  formatDateYYYYMMDD,
  buildScriptTxtContent,
  buildChannelExportArchive,
} from "../../src/client/features/research/utils/zipUtils.ts";

test("splitTextByHighlight safely escapes special regex characters like [00:10] and C++", () => {
  const parts = splitTextByHighlight("Learn C++ at [00:10] today", "C++");
  assert.deepEqual(parts, [
    { text: "Learn ", match: false },
    { text: "C++", match: true },
    { text: " at [00:10] today", match: false },
  ]);

  const bracketParts = splitTextByHighlight("See [00:10] and (test) $100", "[00:10]");
  assert.deepEqual(bracketParts, [
    { text: "See ", match: false },
    { text: "[00:10]", match: true },
    { text: " and (test) $100", match: false },
  ]);
});

test("parseChannelsInput and appendChannelPreset avoid duplicating an existing channel handle", () => {
  assert.deepEqual(parseChannelsInput("@Fireship, \n https://youtube.com/@veritasium"), [
    "@Fireship",
    "https://youtube.com/@veritasium",
  ]);
  const first = appendChannelPreset("@Fireship", "@veritasium");
  assert.equal(first, "@Fireship, @veritasium");
  const duplicate = appendChannelPreset(first, "@fireship");
  assert.equal(duplicate, "@Fireship, @veritasium");
});

test("sortVideos sorts by velocity, views, or newest without mutating input array", () => {
  const input = [
    {
      videoId: "a",
      title: "A",
      thumbnailUrl: "",
      publishedAt: "2026-11-01T00:00:00Z",
      durationSeconds: 120,
      durationLabel: "02:00",
      viewCount: 5000,
      elapsedHours: 50,
      viewVelocity: 100,
      videoUrl: "https://www.youtube.com/watch?v=a",
    },
    {
      videoId: "b",
      title: "B",
      thumbnailUrl: "",
      publishedAt: "2026-11-10T00:00:00Z",
      durationSeconds: 180,
      durationLabel: "03:00",
      viewCount: 1000,
      elapsedHours: 3.3,
      viewVelocity: 300,
      videoUrl: "https://www.youtube.com/watch?v=b",
    },
  ];
  const byViews = sortVideos(input, "views");
  assert.equal(byViews[0].videoId, "a");
  assert.equal(input[0].videoId, "a");

  const byVelocity = sortVideos(input, "velocity");
  assert.equal(byVelocity[0].videoId, "b");

  const byNewest = sortVideos(input, "newest");
  assert.equal(byNewest[0].videoId, "b");
});

test("computeScriptStats and buildFormattedScriptText handle empty segments and filter mode", () => {
  const sample = {
    videoId: "v123",
    language: "English",
    languageCode: "en",
    isGenerated: false,
    plainText: "Hello world from studio",
    segments: [
      { start: 0, timestamp: "00:00", text: "Hello world" },
      { start: 65, timestamp: "01:05", text: "from studio" },
    ],
  };
  const stats = computeScriptStats(sample);
  assert.equal(stats.wordCount, 4);
  assert.equal(stats.segmentCount, 2);
  assert.equal(stats.readingMinutes, 1);

  const emptySegmentsSample = {
    videoId: "v999",
    language: "English",
    languageCode: "en",
    isGenerated: true,
    plainText: "Fallback plain text only",
    segments: [],
  };
  const fallbackStats = computeScriptStats(emptySegmentsSample);
  assert.equal(fallbackStats.wordCount, 4);
  assert.equal(fallbackStats.segmentCount, 0);
  assert.equal(
    buildFormattedScriptText(emptySegmentsSample, "plain", "", "highlight"),
    "Fallback plain text only"
  );

  const filtered = buildFormattedScriptText(sample, "timestamp", "studio", "filter");
  assert.equal(filtered, "[01:05] from studio");
  assert.equal(buildYouTubeTimestampUrl("v123", 65.8), "https://www.youtube.com/watch?v=v123&t=65s");
});

test("sortVideos and selectTopVideos rank by engagement and auto-promote next video when one is excluded", () => {
  const pool = [
    {
      videoId: "v1",
      title: "Vid 1",
      thumbnailUrl: "",
      publishedAt: "2026-11-01T00:00:00Z",
      durationSeconds: 100,
      durationLabel: "01:40",
      viewCount: 10000,
      elapsedHours: 10,
      viewVelocity: 1000,
      likeCount: 100,
      commentCount: 20,
      engagementCount: 120,
      engagementRate: 1.2,
      videoUrl: "https://www.youtube.com/watch?v=v1",
    },
    {
      videoId: "v2",
      title: "Vid 2",
      thumbnailUrl: "",
      publishedAt: "2026-11-02T00:00:00Z",
      durationSeconds: 100,
      durationLabel: "01:40",
      viewCount: 5000,
      elapsedHours: 10,
      viewVelocity: 500,
      likeCount: 800,
      commentCount: 100,
      engagementCount: 900,
      engagementRate: 18,
      videoUrl: "https://www.youtube.com/watch?v=v2",
    },
    {
      videoId: "v3",
      title: "Vid 3",
      thumbnailUrl: "",
      publishedAt: "2026-11-03T00:00:00Z",
      durationSeconds: 100,
      durationLabel: "01:40",
      viewCount: 4000,
      elapsedHours: 10,
      viewVelocity: 400,
      likeCount: 300,
      commentCount: 50,
      engagementCount: 350,
      engagementRate: 8.75,
      videoUrl: "https://www.youtube.com/watch?v=v3",
    },
  ];

  const top2Engagement = selectTopVideos(pool, {
    sortMode: "engagement",
    topLimit: 2,
    excludedVideoIds: [],
  });
  assert.deepEqual(
    top2Engagement.map((v) => v.videoId),
    ["v2", "v3"]
  );

  const afterExcludingV2 = selectTopVideos(pool, {
    sortMode: "engagement",
    topLimit: 2,
    excludedVideoIds: ["v2"],
  });
  assert.deepEqual(
    afterExcludingV2.map((v) => v.videoId),
    ["v3", "v1"]
  );
});

test("buildChannelExportArchive formats filenames as Channel_Date_VideoTitle.txt, prepends video title in content, deduplicates collisions, and outputs valid PKZIP bytes", () => {
  assert.equal(
    sanitizeFileSegment('Fireship: "C++ / Rust?" <2026>*'),
    "Fireship_ C++ _ Rust_ 2026"
  );
  assert.equal(
    formatDateYYYYMMDD(new Date(2026, 10, 13)),
    "2026-11-13"
  );
  assert.equal(
    buildScriptTxtContent("How Linux Works", "Line one line two."),
    "How Linux Works\n\nLine one line two.\n"
  );

  const archive = buildChannelExportArchive("Fireship", "2026-11-13", [
    { title: "God Tier Roadmap: Part 1?", plainText: "First raw script." },
    { title: "God Tier Roadmap: Part 1?", plainText: "Second raw script with same title." },
  ]);

  assert.equal(archive.zipFileName, "Fireship_2026-11-13.zip");
  assert.equal(archive.folderName, "Fireship_2026-11-13");
  assert.equal(archive.files.length, 2);
  assert.equal(
    archive.files[0].fileName,
    "Fireship_2026-11-13_God Tier Roadmap_ Part 1.txt"
  );
  assert.equal(
    archive.files[1].fileName,
    "Fireship_2026-11-13_God Tier Roadmap_ Part 1_2.txt"
  );
  assert.equal(
    archive.files[0].content,
    "God Tier Roadmap: Part 1?\n\nFirst raw script.\n"
  );
  assert.equal(archive.zipBytes[0], 0x50);
  assert.equal(archive.zipBytes[1], 0x4b);
  assert.equal(archive.zipBytes[2], 0x03);
  assert.equal(archive.zipBytes[3], 0x04);
});
