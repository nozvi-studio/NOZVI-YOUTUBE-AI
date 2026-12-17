const CRC32_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c >>> 0;
  }
  return table;
})();

export function computeCrc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc = CRC32_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

/**
 * Sanitize a string for safe OS filenames while preserving readable characters.
 */
export function sanitizeFileSegment(raw: string, maxLen = 80): string {
  const cleaned = String(raw || "")
    .replace(/[\u0000-\u001f\u007f]+/g, " ")
    .replace(/["<>|*]+/g, "")
    .replace(/[/\\:?]+/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^[._\s]+|[._\s]+$/g, "")
    .slice(0, Math.max(1, maxLen))
    .replace(/^[._\s]+|[._\s]+$/g, "");
  return cleaned || "Untitled";
}

export function formatDateYYYYMMDD(date = new Date()): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function buildScriptTxtContent(
  videoTitle: string,
  plainText: string
): string {
  const cleanTitle = String(videoTitle || "").trim();
  const cleanScript = String(plainText || "").trim();
  return `${cleanTitle}\n\n${cleanScript}\n`;
}

function writeUint16LE(buf: Uint8Array, offset: number, val: number) {
  buf[offset] = val & 0xff;
  buf[offset + 1] = (val >>> 8) & 0xff;
}

function writeUint32LE(buf: Uint8Array, offset: number, val: number) {
  buf[offset] = val & 0xff;
  buf[offset + 1] = (val >>> 8) & 0xff;
  buf[offset + 2] = (val >>> 16) & 0xff;
  buf[offset + 3] = (val >>> 24) & 0xff;
}

/**
 * Create a standard PKZIP archive (Store method 0 with UTF-8 general purpose bit flag 0x0800).
 */
export function createZipArchive(
  entries: ReadonlyArray<{ path: string; content: string }>
): Uint8Array {
  const encoder = new TextEncoder();
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  let localOffset = 0;

  for (const entry of entries) {
    const pathBytes = encoder.encode(entry.path);
    const dataBytes = encoder.encode(entry.content);
    const crc = computeCrc32(dataBytes);
    const size = dataBytes.length;

    // Local file header (30 bytes + pathBytes + dataBytes)
    const localHeader = new Uint8Array(30 + pathBytes.length);
    writeUint32LE(localHeader, 0, 0x04034b50); // Local file header signature
    writeUint16LE(localHeader, 4, 20); // Version needed to extract (2.0)
    writeUint16LE(localHeader, 6, 0x0800); // General purpose bit flag: UTF-8 filename
    writeUint16LE(localHeader, 8, 0); // Compression method: 0 (Store)
    writeUint16LE(localHeader, 10, 0); // Last mod file time
    writeUint16LE(localHeader, 12, 0x596d); // Last mod file date
    writeUint32LE(localHeader, 14, crc); // CRC-32
    writeUint32LE(localHeader, 18, size); // Compressed size
    writeUint32LE(localHeader, 22, size); // Uncompressed size
    writeUint16LE(localHeader, 26, pathBytes.length); // File name length
    writeUint16LE(localHeader, 28, 0); // Extra field length
    localHeader.set(pathBytes, 30);

    localParts.push(localHeader, dataBytes);

    // Central directory header (46 bytes + pathBytes)
    const centralHeader = new Uint8Array(46 + pathBytes.length);
    writeUint32LE(centralHeader, 0, 0x02014b50); // Central directory signature
    writeUint16LE(centralHeader, 4, 20); // Version made by
    writeUint16LE(centralHeader, 6, 20); // Version needed to extract
    writeUint16LE(centralHeader, 8, 0x0800); // UTF-8 flag
    writeUint16LE(centralHeader, 10, 0); // Compression method: Store
    writeUint16LE(centralHeader, 12, 0); // File time
    writeUint16LE(centralHeader, 14, 0x596d); // File date
    writeUint32LE(centralHeader, 16, crc); // CRC-32
    writeUint32LE(centralHeader, 20, size); // Compressed size
    writeUint32LE(centralHeader, 24, size); // Uncompressed size
    writeUint16LE(centralHeader, 28, pathBytes.length); // File name length
    writeUint16LE(centralHeader, 30, 0); // Extra field length
    writeUint16LE(centralHeader, 32, 0); // File comment length
    writeUint16LE(centralHeader, 34, 0); // Disk number start
    writeUint16LE(centralHeader, 36, 0); // Internal file attributes
    writeUint32LE(centralHeader, 38, 0); // External file attributes
    writeUint32LE(centralHeader, 42, localOffset); // Relative offset of local header
    centralHeader.set(pathBytes, 46);

    centralParts.push(centralHeader);
    localOffset += localHeader.length + dataBytes.length;
  }

  let centralSize = 0;
  for (const part of centralParts) {
    centralSize += part.length;
  }

  // End of central directory record (22 bytes)
  const eocd = new Uint8Array(22);
  writeUint32LE(eocd, 0, 0x06054b50); // EOCD signature
  writeUint16LE(eocd, 4, 0); // Number of this disk
  writeUint16LE(eocd, 6, 0); // Disk where central directory starts
  writeUint16LE(eocd, 8, entries.length); // Total entries on this disk
  writeUint16LE(eocd, 10, entries.length); // Total entries in central directory
  writeUint32LE(eocd, 12, centralSize); // Size of central directory
  writeUint32LE(eocd, 16, localOffset); // Offset of start of central directory
  writeUint16LE(eocd, 20, 0); // Comment length

  const totalLength = localOffset + centralSize + eocd.length;
  const output = new Uint8Array(totalLength);
  let cursor = 0;
  for (const part of localParts) {
    output.set(part, cursor);
    cursor += part.length;
  }
  for (const part of centralParts) {
    output.set(part, cursor);
    cursor += part.length;
  }
  output.set(eocd, cursor);
  return output;
}

export function buildChannelExportArchive(
  channelTitle: string,
  dateStr: string,
  items: ReadonlyArray<{ title: string; plainText: string }>
): {
  zipFileName: string;
  folderName: string;
  files: Array<{ path: string; fileName: string; content: string }>;
  zipBytes: Uint8Array;
} {
  const safeChannel = sanitizeFileSegment(channelTitle || "Channel", 50);
  const safeDate = sanitizeFileSegment(dateStr || formatDateYYYYMMDD(), 20);
  const folderName = `${safeChannel}_${safeDate}`;
  const zipFileName = `${folderName}.zip`;

  const usedNames = new Map<string, number>();
  const files: Array<{ path: string; fileName: string; content: string }> = [];

  for (const item of items) {
    const safeTitle = sanitizeFileSegment(item.title || "Video", 80);
    const baseStem = `${folderName}_${safeTitle}`;
    const lowerStem = baseStem.toLowerCase();
    const count = (usedNames.get(lowerStem) || 0) + 1;
    usedNames.set(lowerStem, count);

    const fileName =
      count === 1 ? `${baseStem}.txt` : `${baseStem}_${count}.txt`;
    const path = `${folderName}/${fileName}`;
    const content = buildScriptTxtContent(item.title, item.plainText);
    files.push({ path, fileName, content });
  }

  const zipBytes = createZipArchive(files);
  return { zipFileName, folderName, files, zipBytes };
}
