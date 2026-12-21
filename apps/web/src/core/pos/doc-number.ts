/**
 * Client-side document number formatter mirroring apps/api/app/engine/invoice_numbering.py.
 */

export const MAX_DOC_NUMBER_LEN = 16;

export function currentIndianFinancialYear(now: Date = new Date()): string {
  const year = now.getUTCFullYear();
  const month = now.getUTCMonth() + 1;
  const startYear = month >= 4 ? year : year - 1;
  const endYear = (startYear + 1) % 100;
  return `${String(startYear % 100).padStart(2, "0")}-${String(endYear).padStart(2, "0")}`;
}

export function formatDocNumber(prefix: string, financialYear: string, seq: number): string {
  const cleanPrefix = prefix.trim().toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 6);
  if (!cleanPrefix) {
    throw new Error("Invoice prefix cannot be empty.");
  }

  const candidate6 = `${cleanPrefix}/${financialYear}/${String(seq).padStart(6, "0")}`;
  if (candidate6.length <= MAX_DOC_NUMBER_LEN) {
    return candidate6;
  }

  const remWidth = MAX_DOC_NUMBER_LEN - cleanPrefix.length - financialYear.length - 2;
  if (remWidth >= 3 && seq < 10 ** remWidth) {
    return `${cleanPrefix}/${financialYear}/${String(seq).padStart(remWidth, "0")}`;
  }

  const compactFy = financialYear.replace(/-/g, "");
  const remCompact = MAX_DOC_NUMBER_LEN - cleanPrefix.length - compactFy.length - 2;
  if (remCompact >= 1 && seq < 10 ** remCompact) {
    return `${cleanPrefix}/${compactFy}/${String(seq).padStart(remCompact, "0")}`;
  }

  throw new Error(`Sequence ${seq} with prefix "${cleanPrefix}" exceeds 16-char GST limit.`);
}

export function formatProvisionalDocNumber(deviceCode: string, seq: number): string {
  const cleanDev = deviceCode.trim().toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 4) || "DEV";
  const prefix = `OFF-${cleanDev}-`;
  const width = Math.max(1, MAX_DOC_NUMBER_LEN - prefix.length);
  const seqStr = String(seq).padStart(Math.min(4, width), "0");
  return `${prefix}${seqStr}`.slice(0, MAX_DOC_NUMBER_LEN);
}
