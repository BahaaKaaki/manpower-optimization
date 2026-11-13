import type { BUConfiguration } from "../types";

/** One "Saudization by Job Family" field on the Inputs screen. */
export type SaudizationField = {
  family: string;
  /** Starting minimum from the BU configuration (0-1). */
  defaultRate: number;
};

/** Shown when the BU configuration has no "Saudization by Family" sheet: the three
 *  families that had fixed inputs before the list became configurable. */
export const DEFAULT_SAUDIZATION_FIELDS: SaudizationField[] = [
  { family: "Engineer", defaultRate: 0.25 },
  { family: "Representative", defaultRate: 0.6 },
  { family: "Management", defaultRate: 0.35 },
];

/** Friendlier labels for the families whose names don't say what they are. */
const FAMILY_LABELS: Record<string, string> = {
  Representative: "Representative (Sales)",
};

export function saudizationFieldLabel(family: string): string {
  return FAMILY_LABELS[family] ?? family;
}

function clampRate(value: unknown): number {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.min(1, Math.max(0, n));
}

/** The fields to show for a BU: its configured list, or the default three. */
export function saudizationFieldsFromConfig(config: BUConfiguration | null | undefined): SaudizationField[] {
  const list = config?.saudization_families;
  if (!Array.isArray(list)) return DEFAULT_SAUDIZATION_FIELDS;
  const seen = new Set<string>();
  const fields: SaudizationField[] = [];
  for (const entry of list) {
    const family = typeof entry?.family === "string" ? entry.family.trim() : "";
    const key = family.toLowerCase();
    if (!family || seen.has(key)) continue;
    seen.add(key);
    fields.push({ family, defaultRate: clampRate(entry.rate) });
  }
  return fields;
}

/** Starting values for a set of fields. */
export function defaultSaudizationRates(fields: SaudizationField[]): Record<string, number> {
  return Object.fromEntries(fields.map((field) => [field.family, field.defaultRate]));
}

/** Rates to send to the engine: exactly the shown fields, using the on-screen value when the
 *  user changed it and the configured default otherwise. Hidden families get no rule. */
export function effectiveSaudizationRates(
  fields: SaudizationField[],
  onScreen: Record<string, number> | undefined,
): Record<string, number> {
  return Object.fromEntries(
    fields.map((field) => [field.family, clampRate(onScreen?.[field.family] ?? field.defaultRate)]),
  );
}

/** Stable signature of a field list, to tell whether a saved configuration changed it. */
export function saudizationFieldsSignature(fields: SaudizationField[]): string {
  return JSON.stringify(fields.map((field) => [field.family, field.defaultRate]));
}
