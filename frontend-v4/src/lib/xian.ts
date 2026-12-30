export type IndexedFilter = [name: string, value: string];

export function indexedFilterError(rows: IndexedFilter[]): string | null {
  if (rows.length > 3) return "Choose at most three indexed fields.";
  const names = new Set<string>();
  for (const [name, value] of rows) {
    if (!name.trim() || Array.from(name).length > 128) return "Enter a field name of 1–128 characters.";
    if (names.has(name)) return "Use each field name only once.";
    if (new TextEncoder().encode(value).length > 1024) return "Values can contain up to 1,024 UTF-8 bytes.";
    names.add(name);
  }
  return null;
}
