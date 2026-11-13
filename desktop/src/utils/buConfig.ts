import { type AssumptionDefaults, fetchAssumptionDefaults } from "../api/client";
import type { BUConfiguration, BusinessUnitCode } from "../types";
import { persistGet, persistSet } from "./persistence";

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
    saudi_cost_premium: 1.1,
    outsource_cost_discount: null,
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

/** What decides how a payroll is read: the BU and its three mapping tables. */
export function mappingSignature(code: BusinessUnitCode | null, config: BUConfiguration | null | undefined): string {
  return JSON.stringify([
    code,
    config?.profession_mapping ?? {},
    config?.activity_mapping ?? {},
    config?.job_family_mapping ?? {},
  ]);
}
