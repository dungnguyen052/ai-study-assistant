export function normalizeSearchText(value: string) {
  return value.trim().normalize("NFC").toLowerCase();
}
