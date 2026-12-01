import { type AssumptionDefaults, fetchAssumptionDefaults } from "../api/client";
import type { BUConfiguration, BusinessUnitCode } from "../types";
import { persistGet, persistSet } from "./persistence";

/** Saudi labor fully loaded cost premium: a Saudi costs 20% more than a non-Saudi by default. */
export const DEFAULT_SAUDI_COST_PREMIUM = 1.2;
// Versions up to 0.2.0 seeded MGIC's configuration with the old default (1.10).
const OLD_DEFAULT_SAUDI_COST_PREMIUM = 1.1;
const PREMIUM_UPGRADE_KEY = "migrations:mgic-premium-20";
// MGIC's configuration gains its five suppliers and their insurance (they used to be built in).
const SUPPLIERS_UPGRADE_KEY = "migrations:mgic-supplier-insurance";
// MGIC's preset makes Engineer Partially Outsourceable (it used to be Not Outsourceable).
const ENGINEER_UPGRADE_KEY = "migrations:mgic-engineer-partially";
/** Where a family's payroll has no non-Saudis in-house: a non-Saudi costs 20% less than a Saudi. */
export const DEFAULT_NON_SAUDI_SAVING = 0.2;
/** Where a family's payroll has no outsourced workers: outsourcing costs 30% less than a Saudi. */
export const DEFAULT_OUTSOURCING_SAVING = 0.3;
/** The most either saving can be set to. */
export const MAX_COST_SAVING = 0.9;
/** Monthly insurance per outsourced worker (SAR) when nothing else gives an amount. */
export const DEFAULT_SUPPLIER_INSURANCE = 38;

/** Where a BU's configuration is kept on this computer. */
export function buConfigKey(code: BusinessUnitCode | string): string {
  return `bu:${code}:configuration`;
}

function filled(mapping: Record<string, string> | undefined): boolean {
  return Boolean(mapping && Object.keys(mapping).length > 0);
}

/** True once a BU's configuration maps payroll roles to job families. */
export function hasMappings(config: BUConfiguration | null | undefined): boolean {
  if (!config) return false;
  return filled(config.profession_mapping) || filled(config.activity_mapping) || filled(config.job_family_mapping);
}

/** MGIC's starting configuration: the tool's built-in mappings, ratios and drivers. */
export function mgicSeedConfiguration(defaults: AssumptionDefaults): BUConfiguration {
  return {
    profession_mapping: { ...defaults.profession_mapping },
    activity_mapping: { ...defaults.activity_mapping },
    job_family_mapping: { ...defaults.job_family_mapping },
    outsourceability_overrides: { ...defaults.outsourceability },
    ratio_overrides: { ...defaults.max_ratios },
    driver_overrides: { ...defaults.drivers },
    saudi_cost_premium: DEFAULT_SAUDI_COST_PREMIUM,
    outsource_cost_discount: null,
    default_supplier_insurance: defaults.default_supplier_insurance ?? DEFAULT_SUPPLIER_INSURANCE,
    suppliers: (defaults.suppliers ?? []).map((row) => ({ ...row })),
  };
}

/** Older saved MGIC configurations lack the three mapping tables: top them up from the defaults. */
export function migrateMgicConfiguration(stored: BUConfiguration, defaults: AssumptionDefaults): BUConfiguration {
  return {
    ...stored,
    profession_mapping: filled(stored.profession_mapping) ? stored.profession_mapping : { ...defaults.profession_mapping },
    activity_mapping: filled(stored.activity_mapping) ? stored.activity_mapping : { ...defaults.activity_mapping },
    job_family_mapping: filled(stored.job_family_mapping) ? stored.job_family_mapping : { ...defaults.job_family_mapping },
  };
}

/**
 * MGIC ships with the tool's built-in configuration. Save it the first time it is needed, so a
 * fresh install can upload MGIC's payroll without opening its Configuration panel first.
 */
export async function ensureMgicConfiguration(): Promise<BUConfiguration> {
  const stored = await persistGet<BUConfiguration | null>(buConfigKey("MGIC"), null);
  if (
    stored &&
    filled(stored.profession_mapping) &&
    filled(stored.activity_mapping) &&
    filled(stored.job_family_mapping)
  ) {
    return stored;
  }
  const defaults = await fetchAssumptionDefaults();
  const config = stored ? migrateMgicConfiguration(stored, defaults) : mgicSeedConfiguration(defaults);
  await persistSet(buConfigKey("MGIC"), config);
  return config;
}

/**
 * MGIC's saved configuration from an earlier version still carries the old seeded premium
 * (10%). Move it to the new default (20%) once; a value set later on purpose is left alone.
 */
export async function upgradeOldDefaultPremium(
  code: BusinessUnitCode,
  stored: BUConfiguration | null,
): Promise<BUConfiguration | null> {
  if (code !== "MGIC" || !stored) return stored;
  if (await persistGet<boolean>(PREMIUM_UPGRADE_KEY, false)) return stored;
  await persistSet(PREMIUM_UPGRADE_KEY, true);
  if (stored.saudi_cost_premium !== OLD_DEFAULT_SAUDI_COST_PREMIUM) return stored;
  const upgraded = { ...stored, saudi_cost_premium: DEFAULT_SAUDI_COST_PREMIUM };
  await persistSet(buConfigKey(code), upgraded);
  return upgraded;
}

/**
 * MGIC's saved configuration from an earlier version has no suppliers: the tool used to apply
 * their insurance (SAED AZKA 46, ARCO 50, the rest 38) out of sight. Add the five suppliers and
 * the default insurance to it once, so the figures are visible and editable in the configuration.
 * A Suppliers list the user set up themselves is left alone. Needs the engine (for the defaults).
 */
export async function upgradeMgicSuppliers(
  code: BusinessUnitCode,
  stored: BUConfiguration | null,
  defaults?: AssumptionDefaults | null,
): Promise<BUConfiguration | null> {
  if (code !== "MGIC" || !stored) return stored;
  if (await persistGet<boolean>(SUPPLIERS_UPGRADE_KEY, false)) return stored;
  if ((stored.suppliers ?? []).length > 0 && stored.default_supplier_insurance != null) {
    await persistSet(SUPPLIERS_UPGRADE_KEY, true);
    return stored;
  }
  const seed = defaults ?? (await fetchAssumptionDefaults());
  const upgraded: BUConfiguration = {
    ...stored,
    suppliers: (stored.suppliers ?? []).length > 0 ? stored.suppliers : (seed.suppliers ?? []).map((row) => ({ ...row })),
    default_supplier_insurance:
      stored.default_supplier_insurance ?? seed.default_supplier_insurance ?? DEFAULT_SUPPLIER_INSURANCE,
  };
  await persistSet(buConfigKey(code), upgraded);
  await persistSet(SUPPLIERS_UPGRADE_KEY, true);
  return upgraded;
}

/**
 * MGIC's preset now has Engineer as Partially Outsourceable. A configuration saved with the
 * earlier preset (Not Outsourceable) moves once; a value set later on purpose is left alone.
 */
export async function upgradeMgicEngineerOutsourceability(
  code: BusinessUnitCode,
  stored: BUConfiguration | null,
): Promise<BUConfiguration | null> {
  if (code !== "MGIC" || !stored) return stored;
  if (await persistGet<boolean>(ENGINEER_UPGRADE_KEY, false)) return stored;
  await persistSet(ENGINEER_UPGRADE_KEY, true);
  if (stored.outsourceability_overrides?.Engineer !== "Not Outsourceable") return stored;
  const upgraded: BUConfiguration = {
    ...stored,
    outsourceability_overrides: { ...stored.outsourceability_overrides, Engineer: "Partially Outsourceable" },
  };
  await persistSet(buConfigKey(code), upgraded);
  return upgraded;
}

/** What decides how a payroll is read: the BU, its three mapping tables and its supplier terms. */
export function mappingSignature(code: BusinessUnitCode | null, config: BUConfiguration | null | undefined): string {
  return JSON.stringify([
    code,
    config?.profession_mapping ?? {},
    config?.activity_mapping ?? {},
    config?.job_family_mapping ?? {},
    config?.suppliers ?? [],
    config?.default_supplier_insurance ?? null,
  ]);
}
