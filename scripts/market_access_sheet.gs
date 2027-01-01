/**
 * Google Sheet that manages NOZVI Studio accounts and which markets each one may use.
 *
 * Paste this file into the sheet's Apps Script (Extensions > Apps Script), then use the menu
 * "Phân quyền". It talks to the Supabase function in supabase/functions/market-access, which
 * holds the powerful key; the sheet only keeps that function's own secret.
 *
 * How edits are found: the last loaded data is kept in a hidden tab, and only cells that differ
 * from it are sent. Rows are matched by email and columns by market id, never by position.
 *
 * The tabs "Máy", "Công việc", "Đăng nhập" and "Sự kiện" are only for reading and are drawn again
 * on every load. The one cell to fill in there is a machine's own label.
 */

const TAB_ACCOUNTS = "Tài khoản";
const TAB_GRANTS = "Phân quyền";
const TAB_MARKETS = "Thị trường";
const TAB_LOG = "Nhật ký";
const TAB_SNAPSHOT = "_dulieu";
const TAB_MACHINES = "Máy";
const TAB_JOBS = "Công việc";
const TAB_LOGINS = "Đăng nhập";
const TAB_EVENTS = "Sự kiện";

const ACCOUNT_HEADERS = [
  "Email", "Họ tên", "Mật khẩu", "Vai trò", "Trạng thái", "Số thị trường", "Ngày tạo", "Ghi chú", "Kết quả",
];
// The last column holds the market id and is hidden.
const MARKET_HEADERS = ["Mã", "Tên", "Ngôn ngữ", "Đang dùng", "Số người được cấp", "Kết quả", "id"];
const LOG_HEADERS = ["Thời gian", "Người bấm", "Đối tượng", "Thay đổi"];

// The id is hidden, right beside the label so that sorting a few columns moves both.
const MACHINE_HEADERS = ["Tên gọi", "id", "Tên Windows", "Tài khoản", "Trạng thái", "Hoạt động lần cuối"];
const LABEL_KEY = "machine:";
const JOB_HEADERS = [
  "Người", "Máy", "Video", "Thị trường", "Giai đoạn", "Trạng thái", "% xong", "Bắt đầu", "Cập nhật cuối", "Xong lúc",
];
const LOGIN_HEADERS = ["Thời gian", "Tài khoản", "Việc", "Máy"];
const EVENT_HEADERS = ["Thời gian", "Người làm", "Việc", "Nội dung", "Video"];

const STAGES = {
  queued: "Chờ xử lý",
  uploading: "Đang tải lên",
  srt: "Tách phụ đề SRT",
  translate: "Dịch phụ đề",
  tts: "Tạo giọng đọc",
  render: "Xuất video",
  completed: "Hoàn tất",
};
const STATUSES = { running: "Đang chạy", completed: "Hoàn tất", failed: "Lỗi", cancelled: "Đã hủy" };
/** The same names as on the log page of the app (SystemLogsWorkspace.tsx). */
const EVENT_TYPES = {
  drive_batch_queued: "Nạp video từ Google Drive",
  upload_batch_init: "Khởi tạo tải video từ máy",
  task_cancelled: "Hủy xử lý video",
  task_reextract: "Tách lại phụ đề SRT",
  task_retried: "Thử lại tác vụ",
  task_renamed: "Đổi tên video",
  task_deleted: "Xóa video",
  task_files_deleted: "Xóa file của video",
  task_completed: "Hoàn tất tách phụ đề SRT",
  task_requeued: "Đưa lại vào hàng đợi",
  task_failed: "Lỗi tách phụ đề SRT",
  task_translate_started: "Bắt đầu dịch phụ đề",
  task_translate_completed: "Hoàn tất dịch phụ đề",
  task_translate_failed: "Lỗi dịch phụ đề",
  tts_started: "Bắt đầu tạo giọng đọc TTS",
  tts_completed: "Hoàn tất giọng đọc TTS",
  tts_failed: "Lỗi tạo giọng đọc TTS",
  render_started: "Bắt đầu render video",
  render_completed: "Hoàn tất render video",
  render_failed: "Lỗi render video",
  srt_job_added: "Thêm file SRT",
  srt_job_translate_started: "Bắt đầu dịch file SRT",
  srt_job_translate_completed: "Hoàn tất dịch file SRT",
  srt_job_translate_failed: "Lỗi dịch file SRT",
  srt_job_stopped: "Dừng dịch file SRT",
  srt_job_deleted: "Xóa file SRT",
  srt_job_characters_skipped: "Không đọc được nhân vật",
  task_characters_skipped: "Không đọc được nhân vật",
  market_created: "Thêm thị trường",
  market_updated: "Sửa thị trường",
  market_enabled: "Kích hoạt thị trường",
  market_disabled: "Tạm tắt thị trường",
  market_deleted: "Xóa thị trường",
  auth_login: "Đăng nhập",
  auth_logout: "Đăng xuất",
};
/** An open app reports about every 5 minutes. */
const OPEN_MINUTES = 10;

const ACTIVE = "Đang dùng";
const LOCKED = "Đã khóa";
const GREY = "#e0e0e0";
/** Rows below the list that are ready for new accounts. */
const SPARE_ROWS = 50;
/** Rows per request: each one takes the function up to about a second. */
const BATCH_SIZE = 20;
/** A cell holds at most 50,000 characters. */
const SNAPSHOT_CELL = 40000;

const KINDS = ["accounts", "grants", "markets"];

// ---------------------------------------------------------------- menu

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("Phân quyền")
    .addItem("Tải danh sách", "loadList")
    .addItem("Áp dụng", "applyChanges")
    .addItem("Tải theo dõi", "loadActivity")
    .addSeparator()
    .addItem("Thiết lập", "setup")
    .addToUi();
}

function setup() {
  const ui = SpreadsheetApp.getUi();
  const props = PropertiesService.getScriptProperties();
  const answer = ui.prompt(
    "Thiết lập",
    "Dán địa chỉ hàm market-access trên Supabase:",
    ui.ButtonSet.OK_CANCEL
  );
  if (answer.getSelectedButton() !== ui.Button.OK) return;
  const url = answer.getResponseText().trim() || props.getProperty("FUNCTION_URL") || "";
  if (!isFunctionUrl_(url)) {
    ui.alert("Địa chỉ không đúng. Dạng đúng: https://<mã dự án>.supabase.co/functions/v1/market-access");
    return;
  }
  props.setProperty("FUNCTION_URL", url);

  let secret = props.getProperty("ACCESS_SECRET");
  const replace =
    !secret ||
    ui.alert(
      "Tạo mã bí mật mới?",
      "Chọn Có nếu mã cũ bị lộ. Mã mới chỉ dùng được sau khi bạn dán lên Supabase.",
      ui.ButtonSet.YES_NO
    ) === ui.Button.YES;
  if (replace) {
    secret = (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, "");
    props.setProperty("ACCESS_SECRET", secret);
  }

  const book = SpreadsheetApp.getActiveSpreadsheet();
  ScriptApp.getProjectTriggers()
    .filter((trigger) => trigger.getHandlerFunction() === "autoLoad")
    .forEach((trigger) => ScriptApp.deleteTrigger(trigger));
  ScriptApp.newTrigger("autoLoad").forSpreadsheet(book).onOpen().create();

  // The secret is made of the characters 0-9 and a-f only.
  const html = HtmlService.createHtmlOutput(
    '<div style="font-family:sans-serif;font-size:13px">' +
      "<p>Trên Supabase, thêm mã sau vào phần Secrets của Edge Functions.</p>" +
      "<p>Tên: <b>MARKET_ACCESS_SECRET</b></p>" +
      '<p>Giá trị:</p><textarea readonly style="width:100%;height:60px" onclick="this.select()">' +
      secret +
      "</textarea><p>Xong thì bấm Phân quyền, Tải danh sách.</p></div>"
  )
    .setWidth(460)
    .setHeight(260);
  ui.showModalDialog(html, "Mã bí mật");
}

/** The secret must not be sent anywhere else, even if the address was mistyped. */
function isFunctionUrl_(url) {
  return /^https:\/\/[a-z0-9-]+\.supabase\.co\/functions\/v1\/[A-Za-z0-9_-]+$/.test(url);
}

/** Runs when the file is opened. */
function autoLoad() {
  withLock_(() => {
    refresh_();
    try {
      const missing = refreshActivity_();
      if (missing) notify_(missing);
    } catch (err) {
      notify_("Không tải được phần theo dõi. " + err.message);
    }
  });
}

function loadActivity() {
  withLock_(() => {
    notify_(refreshActivity_() || "Đã tải phần theo dõi.");
  });
}

function loadList() {
  withLock_(() => {
    refresh_();
    notify_("Đã tải danh sách.");
  });
}

function applyChanges() {
  let confirmed;
  try {
    confirmed = pendingChanges_();
    if (!confirmed) return;
    const ui = SpreadsheetApp.getUi();
    if (ui.alert("Áp dụng các thay đổi này?", summarize_(confirmed), ui.ButtonSet.YES_NO) !== ui.Button.YES) return;
  } catch (err) {
    notify_(err.message);
    return;
  }
  // Google drops script locks while a dialog is open, so the lock is taken only now, and the
  // tabs are read again: the file may have changed while the question was on screen.
  withLock_(() => {
    const changes = pendingChanges_();
    if (!changes) return;
    if (JSON.stringify(changes) !== JSON.stringify(confirmed)) {
      alert_("Dữ liệu vừa thay đổi trong lúc xác nhận nên chưa áp dụng gì. Hãy bấm Áp dụng lại.");
      return;
    }
    const snapshot = readSnapshot_();
    const by = Session.getActiveUser().getEmail();
    // Switching a market is written to the app's log too, with who did it.
    const results = sendChanges_(changes, (body) => callFunction_(body.markets && by ? { ...body, by } : body));
    writeLog_(changes, results);

    let server = snapshot;
    let loadError = "";
    try {
      server = callFunction_({ action: "list" });
    } catch (err) {
      loadError = " Chưa tải lại được danh sách: " + err.message;
    }
    // Read the tabs last: someone may have typed while the function was working.
    SpreadsheetApp.flush();
    const tabs = readTabs_();
    clearSavedPasswords_(tabs, changes, results);
    draw_(mergeState_(server, snapshot, tabs), results);
    writeSnapshot_(server);

    const failed = KINDS.reduce(
      (count, kind) => count + Object.values(results[kind]).filter((result) => !result.ok).length,
      0
    );
    notify_(
      (failed > 0 ? "Có " + failed + " dòng chưa lưu được. Xem cột Kết quả." : "Đã áp dụng xong.") + loadError
    );
  });
}

/** The edits waiting in the tabs, or null after telling the user why there is nothing to send. */
function pendingChanges_() {
  const snapshot = readSnapshot_();
  if (!snapshot) {
    alert_("Hãy bấm Tải danh sách trước.");
    return null;
  }
  const { changes, errors } = computeChanges_(readTabs_(), snapshot);
  if (errors.length > 0) {
    alert_(errors.join("\n"));
    return null;
  }
  if (changes.length === 0) {
    alert_("Không có thay đổi nào để áp dụng.");
    return null;
  }
  return changes;
}

function refresh_() {
  const server = callFunction_({ action: "list" });
  draw_(mergeState_(server, readSnapshot_(), readTabs_()), emptyResults_());
  writeSnapshot_(server);
}

function withLock_(run) {
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(20000)) {
    notify_("Có người khác đang tải hoặc áp dụng. Hãy thử lại sau ít phút.");
    return;
  }
  try {
    run();
    SpreadsheetApp.flush();
  } catch (err) {
    notify_(err.message);
  } finally {
    lock.releaseLock();
  }
}

function notify_(text) {
  SpreadsheetApp.getActiveSpreadsheet().toast(text, "Phân quyền", 8);
}

function alert_(text) {
  SpreadsheetApp.getUi().alert(text);
}

// ---------------------------------------------------------------- what changed

function normalizeEmail_(value) {
  return String(value === null || value === undefined ? "" : value).trim().toLowerCase();
}

function emptyResults_() {
  return { accounts: {}, grants: {}, markets: {} };
}

function byEmail_(accounts) {
  return new Map(accounts.map((account) => [normalizeEmail_(account.email), account]));
}

/** The cells of one account row that differ from the loaded data. The password is separate. */
function accountEdits_(row, loaded) {
  const edits = {};
  if (row.fullName && row.fullName !== (loaded ? String(loaded.fullName || "").trim() : "")) {
    edits.fullName = row.fullName;
  }
  if (typeof row.isActive === "boolean" && row.isActive !== (loaded ? loaded.isActive : true)) {
    edits.isActive = row.isActive;
  }
  return edits;
}

/** Market ids whose tick differs from the loaded data. Cells without a tick box are not edits. */
function editedMarkets_(ticks, loaded, marketIds) {
  const before = new Set(loaded ? loaded.marketIds : []);
  return marketIds.filter((id) => typeof ticks[id] === "boolean" && ticks[id] !== before.has(id));
}

/**
 * One entry per row to send: { kind, key, target, notes, row }. `notes` says what changed in
 * words, for the summary and the log, and never holds a password.
 */
function computeChanges_(tabs, snapshot) {
  const changes = [];
  const errors = [];
  const loaded = byEmail_(snapshot.accounts);
  const codes = new Map(snapshot.markets.map((market) => [market.id, market.code]));

  const seen = new Set();
  tabs.accounts.forEach((row) => {
    if (!row.email) {
      if (row.password || row.fullName) errors.push("Có dòng ở trang Tài khoản chưa nhập email.");
      return;
    }
    if (seen.has(row.email)) {
      errors.push("Email " + row.email + " có nhiều dòng ở trang Tài khoản.");
      return;
    }
    seen.add(row.email);
    const before = loaded.get(row.email);
    const edits = accountEdits_(row, before);
    const notes = [];
    if (!before) notes.push("Tạo tài khoản");
    if (before && edits.fullName) notes.push("Đổi tên thành " + edits.fullName);
    if ("isActive" in edits) notes.push(edits.isActive ? "Mở khóa" : "Khóa");
    if (before && row.password) notes.push("Đặt lại mật khẩu");
    if (notes.length === 0) return;
    const sent = Object.assign({ email: row.email }, edits);
    if (row.password) sent.password = row.password;
    changes.push({ kind: "accounts", key: row.email, target: row.email, notes, row: sent });
  });

  const seenGrants = new Set();
  tabs.grants.forEach((row) => {
    if (!row.email) return;
    if (seenGrants.has(row.email)) {
      errors.push("Email " + row.email + " có nhiều dòng ở trang Phân quyền.");
      return;
    }
    seenGrants.add(row.email);
    const columns = editedMarkets_(row.ticks, loaded.get(row.email), [...codes.keys()]);
    if (columns.length === 0) return;
    const granted = columns.filter((id) => row.ticks[id]);
    const removed = columns.filter((id) => !row.ticks[id]);
    const names = (ids) => ids.map((id) => codes.get(id)).join(", ");
    const notes = [];
    if (granted.length > 0) notes.push("Cấp " + names(granted));
    if (removed.length > 0) notes.push("Thu " + names(removed));
    changes.push({
      kind: "grants", key: row.email, target: row.email, notes, row: { email: row.email, columns, granted },
    });
  });

  const marketsBefore = new Map(snapshot.markets.map((market) => [market.id, market]));
  tabs.markets.forEach((row) => {
    const before = marketsBefore.get(row.id);
    if (!before || typeof row.isActive !== "boolean" || row.isActive === before.isActive) return;
    changes.push({
      kind: "markets",
      key: row.id,
      target: before.code,
      notes: [row.isActive ? "Bật thị trường" : "Tắt thị trường"],
      row: { id: row.id, isActive: row.isActive },
    });
  });
  return { changes, errors: [...new Set(errors)] };
}

function summarize_(changes) {
  const lines = changes.slice(0, 20).map((change) => change.target + ": " + change.notes.join("; "));
  if (changes.length > 20) lines.push("Và " + (changes.length - 20) + " dòng khác.");
  return lines.join("\n");
}

/** Send in small parts. After a failed request the rest is not sent, and says so. */
function sendChanges_(changes, send) {
  const results = emptyResults_();
  let failure = "";
  KINDS.forEach((kind) => {
    const rows = changes.filter((change) => change.kind === kind);
    for (let start = 0; start < rows.length; start += BATCH_SIZE) {
      const part = rows.slice(start, start + BATCH_SIZE);
      part.forEach((change) => {
        results[kind][change.key] = { ok: false, message: failure ? "Chưa gửi. Hãy bấm Áp dụng lại." : "" };
      });
      if (failure) continue;
      try {
        const reply = send({ action: "apply", [kind]: part.map((change) => change.row) });
        (reply[kind] || []).forEach((result) => {
          results[kind][result.key] = { ok: result.ok === true, message: String(result.message) };
        });
      } catch (err) {
        failure = err.message;
        part.forEach((change) => {
          results[kind][change.key] = { ok: false, message: failure };
        });
      }
    }
  });
  return results;
}

/** Forget the passwords that were saved, but not one typed since. */
function clearSavedPasswords_(tabs, changes, results) {
  const saved = new Map(
    changes
      .filter((change) => change.kind === "accounts" && results.accounts[change.key].ok)
      .map((change) => [change.key, change.row.password])
  );
  tabs.accounts.forEach((row) => {
    if (row.password && saved.get(row.email) === row.password) row.password = "";
  });
}

// ---------------------------------------------------------------- what to show

/** Fresh data with the edits that were not applied yet, the notes and the new rows on top. */
function mergeState_(server, snapshot, tabs) {
  const loaded = snapshot ? byEmail_(snapshot.accounts) : new Map();
  const loadedMarkets = new Map((snapshot ? snapshot.markets : []).map((market) => [market.id, market]));
  const existing = byEmail_(server.accounts);
  const typed = byEmail_(tabs.accounts.filter((row) => row.email));
  const ticked = byEmail_(tabs.grants.filter((row) => row.email));
  const marketIds = server.markets.map((market) => market.id);

  const accounts = server.accounts.map((account) => {
    const email = normalizeEmail_(account.email);
    const row = typed.get(email);
    // A row for an account that was just created is not "loaded" yet, but what it says is known.
    // Edits on an admin are always refused, so they are not kept either.
    const isEditable = account.role !== "admin";
    const edits = isEditable && row && loaded.has(email) ? accountEdits_(row, loaded.get(email)) : {};
    return Object.assign(
      {
        email,
        fullName: account.fullName,
        isActive: account.isActive,
        role: account.role,
        createdAt: account.createdAt,
        password: row && isEditable ? row.password : "",
        note: row ? row.note : "",
        marketIds: account.marketIds.filter((id) => marketIds.includes(id)),
      },
      edits
    );
  });
  // New rows wait for the next "Áp dụng". An account deleted on Supabase is not one of them.
  tabs.accounts.forEach((row) => {
    const isNew = row.email ? !existing.has(row.email) && !loaded.has(row.email) : row.password || row.fullName || row.note;
    if (isNew) {
      accounts.push(Object.assign({ role: "member", createdAt: "", marketIds: [] }, row));
    }
  });

  const grants = accounts
    .filter((account) => account.email)
    .map((account) => {
      const ticks = {};
      marketIds.forEach((id) => {
        ticks[id] = account.marketIds.includes(id);
      });
      const row = ticked.get(account.email);
      if (row) {
        const known = marketIds.filter((id) => loadedMarkets.has(id));
        editedMarkets_(row.ticks, loaded.get(account.email), known).forEach((id) => {
          ticks[id] = row.ticks[id];
        });
      }
      return { email: account.email, fullName: account.fullName, role: account.role, ticks };
    });

  const typedMarkets = new Map(tabs.markets.map((row) => [row.id, row]));
  const markets = server.markets.map((market) => {
    const row = typedMarkets.get(market.id);
    const before = loadedMarkets.get(market.id);
    const edited = row && before && typeof row.isActive === "boolean" && row.isActive !== before.isActive;
    return Object.assign({}, market, {
      wanted: edited ? row.isActive : market.isActive,
      memberCount: server.accounts.filter(
        (account) => account.role === "member" && account.marketIds.includes(market.id)
      ).length,
    });
  });
  return { accounts, grants, markets };
}

// ---------------------------------------------------------------- reading and writing the tabs

/** Names come from people: one that starts like a formula must stay text. */
function asText_(value) {
  const text = String(value === null || value === undefined ? "" : value);
  return /^[=+\-@']/.test(text) ? "'" + text : text;
}

function fromText_(value) {
  return String(value === null || value === undefined ? "" : value).replace(/^'(?=[=+\-@'])/, "");
}

function tab_(name, headers) {
  const book = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = book.getSheetByName(name);
  if (!sheet) {
    sheet = book.insertSheet(name);
    if (headers) {
      sheet.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight("bold");
      sheet.setFrozenRows(1);
    }
  }
  return sheet;
}

function readRows_(name, firstRow) {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(name);
  if (!sheet) return [];
  const rows = sheet.getLastRow() - firstRow + 1;
  const columns = sheet.getLastColumn();
  return rows > 0 && columns > 0 ? sheet.getRange(firstRow, 1, rows, columns).getValues() : [];
}

function readTabs_() {
  const accounts = readRows_(TAB_ACCOUNTS, 2).map((cells) => ({
    email: normalizeEmail_(fromText_(cells[0])),
    fullName: fromText_(cells[1]).trim(),
    password: fromText_(cells[2]),
    // Anything else, an empty cell included, says nothing about the status.
    isActive: { [ACTIVE]: true, [LOCKED]: false }[String(cells[4]).trim()],
    note: fromText_(cells[7]),
  }));
  const [ids = [], , ...grantRows] = readRows_(TAB_GRANTS, 1);
  const grants = grantRows.map((cells) => {
    const ticks = {};
    ids.forEach((id, column) => {
      if (column >= 2 && id) ticks[id] = cells[column];
    });
    return { email: normalizeEmail_(fromText_(cells[0])), ticks };
  });
  const markets = readRows_(TAB_MARKETS, 2).map((cells) => ({ id: String(cells[6] || ""), isActive: cells[3] }));
  return { accounts, grants, markets };
}

function message_(results, key) {
  return results[key] ? asText_(results[key].message) : "";
}

/** Empty the tab below `firstRow`, tick boxes and colours included. */
function clearFrom_(sheet, firstRow) {
  const rows = sheet.getMaxRows() - firstRow + 1;
  if (rows < 1) return;
  sheet
    .getRange(firstRow, 1, rows, sheet.getMaxColumns())
    .clearContent()
    .clearDataValidations()
    .setBackground(null);
}

function ensureSize_(sheet, rows, columns) {
  if (sheet.getMaxRows() < rows) sheet.insertRowsAfter(sheet.getMaxRows(), rows - sheet.getMaxRows());
  if (sheet.getMaxColumns() < columns) {
    sheet.insertColumnsAfter(sheet.getMaxColumns(), columns - sheet.getMaxColumns());
  }
}

function draw_(state, results) {
  drawAccounts_(state, results.accounts);
  drawGrants_(state, results.grants);
  drawMarkets_(state, results.markets);
  tab_(TAB_LOG, LOG_HEADERS);
}

function drawAccounts_(state, results) {
  const sheet = tab_(TAB_ACCOUNTS, ACCOUNT_HEADERS);
  const timeZone = SpreadsheetApp.getActiveSpreadsheet().getSpreadsheetTimeZone();
  const rows = state.accounts.map((account) => [
    asText_(account.email),
    asText_(account.fullName),
    asText_(account.password),
    account.role === "admin" ? "Quản trị viên" : "Thành viên",
    account.isActive === false ? LOCKED : ACTIVE,
    account.role === "admin" ? "Tất cả" : account.marketIds.length,
    account.createdAt ? Utilities.formatDate(new Date(account.createdAt), timeZone, "dd/MM/yyyy") : "",
    asText_(account.note),
    message_(results, account.email),
  ]);
  ensureSize_(sheet, rows.length + 1 + SPARE_ROWS, ACCOUNT_HEADERS.length);
  clearFrom_(sheet, 2);
  const editable = rows.length + SPARE_ROWS;
  sheet.getRange(2, 1, editable, 3).setNumberFormat("@");
  sheet.getRange(2, 7, editable, 2).setNumberFormat("@");
  sheet
    .getRange(2, 5, editable, 1)
    .setDataValidation(
      SpreadsheetApp.newDataValidation().requireValueInList([ACTIVE, LOCKED], true).setAllowInvalid(false).build()
    );
  if (rows.length === 0) return;
  sheet.getRange(2, 1, rows.length, ACCOUNT_HEADERS.length).setValues(rows);
  state.accounts.forEach((account, i) => {
    if (account.role === "admin") sheet.getRange(i + 2, 1, 1, ACCOUNT_HEADERS.length).setBackground(GREY);
  });
}

function drawGrants_(state, results) {
  const sheet = tab_(TAB_GRANTS);
  const width = state.markets.length + 3;
  const ids = ["", "", ...state.markets.map((market) => market.id), ""];
  const headers = ["Email", "Họ tên", ...state.markets.map((market) => asText_(market.code)), "Kết quả"];
  const rows = state.grants.map((grant) => [
    asText_(grant.email),
    asText_(grant.fullName),
    // An admin may use every market, so there is nothing to tick.
    ...state.markets.map((market) => (grant.role === "admin" ? "" : grant.ticks[market.id])),
    message_(results, grant.email),
  ]);
  ensureSize_(sheet, rows.length + 2, width);
  clearFrom_(sheet, 1);
  sheet.getRange(1, 1, 2, width).setValues([ids, headers]).setFontWeight("bold");
  sheet.hideRows(1);
  sheet.setFrozenRows(2);
  if (rows.length === 0) return;
  sheet.getRange(3, 1, rows.length, 2).setNumberFormat("@");
  state.grants.forEach((grant, i) => {
    if (grant.role === "admin") {
      sheet.getRange(i + 3, 1, 1, width).setBackground(GREY);
    } else if (state.markets.length > 0) {
      sheet.getRange(i + 3, 3, 1, state.markets.length).insertCheckboxes();
    }
  });
  state.markets.forEach((market, i) => {
    if (!market.isActive) sheet.getRange(2, i + 3, rows.length + 1, 1).setBackground(GREY);
  });
  sheet.getRange(3, 1, rows.length, width).setValues(rows);
}

function drawMarkets_(state, results) {
  const sheet = tab_(TAB_MARKETS, MARKET_HEADERS);
  const rows = state.markets.map((market) => [
    asText_(market.code),
    asText_(market.name),
    asText_(market.targetLanguage),
    market.wanted,
    market.memberCount,
    message_(results, market.id),
    market.id,
  ]);
  ensureSize_(sheet, rows.length + 1, MARKET_HEADERS.length);
  clearFrom_(sheet, 2);
  sheet.hideColumns(MARKET_HEADERS.length);
  if (rows.length === 0) return;
  sheet.getRange(2, 4, rows.length, 1).insertCheckboxes();
  sheet.getRange(2, 1, rows.length, MARKET_HEADERS.length).setValues(rows);
}

function writeLog_(changes, results) {
  const sheet = tab_(TAB_LOG, LOG_HEADERS);
  const now = new Date();
  const user = Session.getActiveUser().getEmail() || "Không rõ";
  const rows = changes
    .filter((change) => results[change.kind][change.key].ok)
    .map((change) => [now, asText_(user), asText_(change.target), asText_(change.notes.join("; "))]);
  if (rows.length === 0) return;
  const start = sheet.getLastRow() + 1;
  ensureSize_(sheet, start + rows.length - 1, LOG_HEADERS.length);
  sheet.getRange(start, 1, rows.length, 1).setNumberFormat("dd/MM/yyyy HH:mm:ss");
  sheet.getRange(start, 1, rows.length, LOG_HEADERS.length).setValues(rows);
}

function readSnapshot_() {
  const text = readRows_(TAB_SNAPSHOT, 1).map((cells) => cells[0]).join("");
  try {
    return text ? JSON.parse(text) : null;
  } catch (err) {
    // Someone edited the hidden tab: load everything again.
    return null;
  }
}

function writeSnapshot_(server) {
  const sheet = tab_(TAB_SNAPSHOT);
  sheet.hideSheet();
  const text = JSON.stringify({ accounts: server.accounts, markets: server.markets });
  const rows = [];
  for (let start = 0; start < text.length; start += SNAPSHOT_CELL) rows.push([text.slice(start, start + SNAPSHOT_CELL)]);
  clearFrom_(sheet, 1);
  ensureSize_(sheet, rows.length, 1);
  sheet.getRange(1, 1, rows.length, 1).setNumberFormat("@").setValues(rows);
}

// ---------------------------------------------------------------- machines, jobs, sign-ins, events

/** Returns what could not be loaded and why, or "". */
function refreshActivity_() {
  let activity;
  try {
    activity = callFunction_({ action: "activity" });
  } catch (err) {
    if (err.message !== "Yêu cầu không hợp lệ.") throw err;
    throw new Error("Hàm trên Supabase là bản cũ. Hãy dán lại file index.ts.");
  }
  // Checked before anything is drawn, so that it is all or nothing.
  [
    [TAB_MACHINES, MACHINE_HEADERS],
    [TAB_JOBS, JOB_HEADERS],
    [TAB_LOGINS, LOGIN_HEADERS],
    [TAB_EVENTS, EVENT_HEADERS],
  ].forEach(([name, headers]) => {
    const [cells] = readRows_(name, 1);
    if (cells && headers.some((header, i) => String(cells[i]) !== header)) {
      throw new Error('Trang "' + name + '" có cột bị đổi hoặc nội dung khác. Hãy trả lại các cột, hoặc đổi tên trang đó rồi tải lại.');
    }
  });
  const labels = readLabels_();
  drawMachines_(activity.machines, labels);
  drawJobs_(activity.jobs, activity.machines, labels);
  drawLogins_(activity.logins, labels);
  if (activity.events === undefined) return "Chưa có trang Sự kiện: hãy dán lại file index.ts lên Supabase.";
  if (activity.events === null) return "Chưa có trang Sự kiện: cần nâng cấp database trước.";
  drawEvents_(activity.events);
  return "";
}

/**
 * Machine id -> label. They are kept outside the tab, so one is not lost while its machine is
 * away. A machine can have several rows: a cell that differs from what was kept is an edit.
 */
function readLabels_() {
  const props = PropertiesService.getDocumentProperties();
  const kept = props.getProperties();
  const labels = new Map(
    Object.keys(kept)
      .filter((key) => key.startsWith(LABEL_KEY))
      .map((key) => [key.slice(LABEL_KEY.length), kept[key]])
  );
  readRows_(TAB_MACHINES, 2).forEach((cells) => {
    const [typed, id] = cells.map((cell) => fromText_(cell).trim());
    if (!id || typed === (kept[LABEL_KEY + id] || "")) return;
    labels.set(id, typed);
    props.setProperty(LABEL_KEY + id, typed);
  });
  return labels;
}

/** Fill a read-only tab. `dates` are the numbers of the columns that hold a time. */
function drawTable_(name, headers, rows, dates) {
  const sheet = tab_(name, headers);
  ensureSize_(sheet, rows.length + 1, headers.length);
  sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
  clearFrom_(sheet, 2);
  if (rows.length === 0) return sheet;
  sheet.getRange(2, 1, rows.length, headers.length).setNumberFormat("@");
  dates.forEach((column) => sheet.getRange(2, column, rows.length, 1).setNumberFormat("dd/MM/yyyy HH:mm"));
  sheet.getRange(2, 1, rows.length, headers.length).setValues(rows);
  return sheet;
}

function toDate_(value) {
  return value ? new Date(value) : "";
}

function machineStatus_(row) {
  if (!row.signedIn) return "Đã đăng xuất";
  const minutes = (Date.now() - new Date(row.lastSeenAt).getTime()) / 60000;
  return minutes <= OPEN_MINUTES ? "Đang mở app" : "Đã đăng nhập, không mở app";
}

function drawMachines_(machines, labels) {
  const rows = machines
    .slice()
    .sort(
      (a, b) =>
        a.machineName.localeCompare(b.machineName) ||
        a.machineId.localeCompare(b.machineId) ||
        Number(b.signedIn) - Number(a.signedIn) ||
        new Date(b.lastSeenAt) - new Date(a.lastSeenAt)
    )
    .map((row) => [
      asText_(labels.get(row.machineId)),
      row.machineId,
      asText_(row.machineName),
      asText_(row.email),
      machineStatus_(row),
      toDate_(row.lastSeenAt),
    ]);
  drawTable_(TAB_MACHINES, MACHINE_HEADERS, rows, [6]).hideColumns(2);
}

function drawJobs_(jobs, machines, labels) {
  // Jobs only know the Windows name, which two machines can share.
  const idsByName = new Map();
  machines.forEach((row) => {
    idsByName.set(row.machineName, (idsByName.get(row.machineName) || new Set()).add(row.machineId));
  });
  const rows = jobs.map((job) => {
    const ids = [...(idsByName.get(job.machineName) || [])];
    const label = ids.length === 1 ? labels.get(ids[0]) : "";
    return [
      asText_(job.email),
      asText_(label || job.machineName),
      asText_(job.videoName),
      asText_(job.marketCodes.join(", ")),
      asText_(STAGES[job.stage] || job.stage),
      asText_(STATUSES[job.status] || job.status),
      job.progress + "%",
      toDate_(job.startedAt),
      toDate_(job.updatedAt),
      toDate_(job.finishedAt),
    ];
  });
  drawTable_(TAB_JOBS, JOB_HEADERS, rows, [8, 9, 10]);
}

function drawLogins_(logins, labels) {
  const rows = logins.map((row) => [
    toDate_(row.at),
    asText_(row.email),
    row.event === "login" ? "Đăng nhập" : "Đăng xuất",
    asText_(labels.get(row.machineId) || row.machineName),
  ]);
  drawTable_(TAB_LOGINS, LOGIN_HEADERS, rows, [1]);
}

function drawEvents_(events) {
  const rows = events.map((row) => [
    toDate_(row.at),
    asText_(row.email),
    asText_(EVENT_TYPES[row.type] || row.type),
    asText_(row.message),
    asText_(row.videoName),
  ]);
  drawTable_(TAB_EVENTS, EVENT_HEADERS, rows, [1]);
}

// ---------------------------------------------------------------- the function on Supabase

function callFunction_(body) {
  const props = PropertiesService.getScriptProperties();
  const url = props.getProperty("FUNCTION_URL") || "";
  const secret = props.getProperty("ACCESS_SECRET") || "";
  if (!isFunctionUrl_(url) || !secret) throw new Error("Hãy chạy Thiết lập trước.");
  let response;
  try {
    response = UrlFetchApp.fetch(url, {
      method: "post",
      contentType: "application/json",
      headers: { "x-access-secret": secret },
      payload: JSON.stringify(body),
      muteHttpExceptions: true,
      followRedirects: false,
    });
  } catch (err) {
    throw new Error("Không kết nối được Supabase. Hãy thử lại.");
  }
  let reply = null;
  try {
    reply = JSON.parse(response.getContentText());
  } catch (err) {
    // Not from our function, for example a Supabase error page.
  }
  const status = response.getResponseCode();
  if (status !== 200 || !reply) {
    throw new Error((reply && reply.error) || "Supabase trả lỗi (mã " + status + "). Hãy thử lại.");
  }
  return reply;
}
