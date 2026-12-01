import { useEffect, useRef, useState } from "react";

import {
  exportBUConfiguration,
  fetchAssumptionDefaults,
  importBUConfiguration,
  type AssumptionDefaults,
} from "../api/client";
import { type BUConfiguration, type BusinessUnitCode } from "../types";
import {
  DEFAULT_NON_SAUDI_SAVING,
  DEFAULT_OUTSOURCING_SAVING,
  DEFAULT_SUPPLIER_INSURANCE,
  migrateMgicConfiguration,
  mgicSeedConfiguration,
  upgradeMgicEngineerOutsourceability,
  upgradeMgicSuppliers,
} from "../utils/buConfig";
import { persistGet, persistSet } from "../utils/persistence";
import { saudizationFieldLabel, saudizationFieldsFromConfig } from "../utils/saudization";

type Props = {
  buCode: BusinessUnitCode;
  buName: string;
  onClose: () => void;
  onSaved?: (code: BusinessUnitCode) => void;
};

function configKey(code: BusinessUnitCode) {
  return `bu:${code}:configuration`;
}

const EMPTY_CONFIG: BUConfiguration = {
  outsourceability_overrides: {},
  ratio_overrides: {},
  driver_overrides: {},
  saudi_cost_premium: null,
  non_saudi_saving: null,
  outsourcing_saving: null,
  outsource_cost_discount: null,
  default_supplier_insurance: null,
  suppliers: [],
};

export function BUConfigurationPanel({ buCode, buName, onClose, onSaved }: Props) {
  const [defaults, setDefaults] = useState<AssumptionDefaults | null>(null);
  const [config, setConfig] = useState<BUConfiguration>(EMPTY_CONFIG);
  const [hasSavedConfig, setHasSavedConfig] = useState<boolean>(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [importErrors, setImportErrors] = useState<string[]>([]);
  const [importStatus, setImportStatus] = useState<string | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  function handleDroppedFile(file: File | undefined) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".xlsx")) {
      setImportErrors(["Only .xlsx files are accepted."]);
      setImportStatus("Wrong file type.");
      return;
    }
    void handleUploadFile(file);
  }

  useEffect(() => {
    let cancelled = false;

    // Reset state synchronously when buCode changes. If a previous BU's data is
    // sitting in state (e.g. the user opened MGIC first which gets seeded, then
    // switched to Sphinx), wiping here guarantees an empty starting point even
    // before the async bootstrap finishes loading the new BU's stored config.
    setConfig(EMPTY_CONFIG);
    setHasSavedConfig(false);

    async function bootstrap() {
      const stored = await persistGet<BUConfiguration | null>(configKey(buCode), null);
      if (cancelled) return;

      // Defaults are needed both for the "valid values" reference (Excel side) and as the
      // seed for MGIC's first-open. Fetch in parallel; on failure the panel still renders
      // with whatever saved state we have.
      let fetchedDefaults: AssumptionDefaults | null = null;
      try {
        fetchedDefaults = await fetchAssumptionDefaults();
        if (cancelled) return;
        setDefaults(fetchedDefaults);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      }

      if (stored) {
        // Forward-migration for MGIC: legacy PR-#2 stored configs only carry
        // outsourceability/ratios/drivers — the three new mapping dicts are missing,
        // which would make the panel show "not configured" for those sections.
        // Top up the missing dicts from the tool's canonical defaults so MGIC always
        // appears fully configured. Other BUs are left alone (they're user-supplied).
        const needsMigration =
          buCode === "MGIC" &&
          fetchedDefaults &&
          (!stored.profession_mapping ||
            Object.keys(stored.profession_mapping).length === 0 ||
            !stored.activity_mapping ||
            Object.keys(stored.activity_mapping).length === 0 ||
            !stored.job_family_mapping ||
            Object.keys(stored.job_family_mapping).length === 0);
        let current = stored;
        if (needsMigration && fetchedDefaults) {
          current = migrateMgicConfiguration(stored, fetchedDefaults);
          await persistSet(configKey(buCode), current);
          if (cancelled) return;
        }
        if (fetchedDefaults) {
          // MGIC's five suppliers and their insurance, added once to a configuration saved
          // before they moved out of the code.
          current = (await upgradeMgicSuppliers(buCode, current, fetchedDefaults)) ?? current;
          if (cancelled) return;
        }
        // MGIC's preset has Engineer as Partially Outsourceable; move an earlier saved one once.
        current = (await upgradeMgicEngineerOutsourceability(buCode, current)) ?? current;
        if (cancelled) return;
        setConfig(current);
        setHasSavedConfig(true);
        return;
      }

      // MGIC ships preconfigured with the tool's canonical defaults. If nothing is saved
      // yet, seed it here so the download Excel comes back pre-filled and the user can
      // just edit whichever rows they want to change. Other BUs stay empty until the
      // user uploads a configuration for them.
      if (buCode === "MGIC" && fetchedDefaults) {
        const seeded = mgicSeedConfiguration(fetchedDefaults);
        await persistSet(configKey(buCode), seeded);
        if (cancelled) return;
        setConfig(seeded);
        setHasSavedConfig(true);
        return;
      }

      setConfig(EMPTY_CONFIG);
      setHasSavedConfig(false);
    }

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [buCode]);

  async function saveAll() {
    setSaving(true);
    try {
      await persistSet(configKey(buCode), config);
      onSaved?.(buCode);
      onClose();
    } finally {
      setSaving(false);
    }
  }

  async function handleDownload() {
    try {
      await exportBUConfiguration({
        bu_code: buCode,
        bu_name: buName,
        configuration: config,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleUploadFile(file: File) {
    setImportErrors([]);
    setImportStatus("Reading file…");
    try {
      const result = await importBUConfiguration(file);
      if (result.errors.length > 0) {
        setImportErrors(result.errors);
        setImportStatus(`Found ${result.errors.length} issue${result.errors.length === 1 ? "" : "s"}. Please fix the values shown below and try again.`);
        return;
      }
      setConfig(result.configuration);
      setHasSavedConfig(true);
      // Persist the imported config immediately. Previously it only lived in
      // component state until the user clicked "Use this BU" (saveAll); if they
      // navigated away or ran an optimization first, the optimize path read the
      // stale persisted config and the edited values appeared to reset
      // (consultant R6: edited 1:40 -> 1:20, but optimize used 1:40). Persisting
      // on a clean import makes the uploaded values durable right away.
      await persistSet(configKey(buCode), result.configuration);
      onSaved?.(buCode);
      setImportStatus("Values imported and saved. Review below, or click Use this BU to continue.");
    } catch (err) {
      setImportErrors([err instanceof Error ? err.message : String(err)]);
      setImportStatus("Upload failed.");
    }
  }

  if (error) {
    return (
      <div className="bu-config-panel">
        <p className="bu-config-error">Could not load configuration defaults: {error}</p>
        <button className="btn btn-secondary" onClick={onClose}>Back to BU Selection</button>
      </div>
    );
  }

  if (!defaults) {
    return (
      <div className="bu-config-panel">
        <p className="bu-config-loading">Loading configuration defaults…</p>
      </div>
    );
  }

  const professionMappingRows = hasSavedConfig && config.profession_mapping
    ? Object.entries(config.profession_mapping).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const activityMappingRows = hasSavedConfig && config.activity_mapping
    ? Object.entries(config.activity_mapping).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const jobFamilyMappingRows = hasSavedConfig && config.job_family_mapping
    ? Object.entries(config.job_family_mapping).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const outsourceabilityRows = hasSavedConfig
    ? Object.entries(config.outsourceability_overrides).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const ratioRows = hasSavedConfig
    ? Object.entries(config.ratio_overrides).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const driverRows = hasSavedConfig
    ? Object.entries(config.driver_overrides).sort(([a], [b]) => a.localeCompare(b))
    : [];
  // Saudization by Job Family: the configured list, or the tool's default three when the
  // configuration has no "Saudization by Family" sheet.
  const saudizationIsConfigured = Array.isArray(config.saudization_families);
  const saudizationRows = hasSavedConfig ? saudizationFieldsFromConfig(config) : [];
  const supplierRows = hasSavedConfig ? config.suppliers ?? [] : [];
  const defaultInsurance = config.default_supplier_insurance ?? DEFAULT_SUPPLIER_INSURANCE;

  return (
    <div className="bu-config-panel">
      <div className="bu-config-head">
        <div>
          <span className="bu-config-eyebrow">Configuration</span>
          <h2>{buName}</h2>
          <p className="bu-config-hint">
            {hasSavedConfig ? (
              <>
                Review {buName}'s configuration below. To change any value, download the
                Excel, edit it, and upload it back. Click <strong>Use this BU</strong> when
                you're ready to continue.
              </>
            ) : (
              <>
                {buName} hasn't been set up yet. Download the starter Excel, fill it in for
                this Business Unit, then upload it back to activate.
              </>
            )}
          </p>
        </div>
        <div className="bu-config-actions">
          <button className="btn btn-secondary" onClick={onClose} disabled={saving}>
            Back
          </button>
          <button
            className="btn btn-primary"
            onClick={() => void saveAll()}
            disabled={saving || !hasSavedConfig}
            title={!hasSavedConfig ? "Upload a configuration Excel first." : undefined}
          >
            {saving ? "Saving…" : "Use this BU"}
          </button>
        </div>
      </div>

      <section className="bu-config-section bu-config-io">
        <div className="bu-config-io-head">
          <span className="bu-config-io-eyebrow">Configuration via Excel</span>
          <h3>Edit values in Excel, upload to apply</h3>
        </div>

        <div className="bu-config-io-grid">
          {/* Step 1: Download */}
          <div className="bu-config-io-card bu-config-io-card--download">
            <div className="bu-config-io-card-step">Step 1</div>
            <div className="bu-config-io-card-icon" aria-hidden>
              <svg viewBox="0 0 48 48" fill="none">
                <rect x="8" y="6" width="28" height="36" rx="3" stroke="currentColor" strokeWidth="1.8" />
                <path d="M8 14h28M8 22h28M8 30h28" stroke="currentColor" strokeWidth="1.2" opacity="0.4" />
                <circle cx="38" cy="36" r="9" fill="#fff" stroke="currentColor" strokeWidth="1.8" />
                <path
                  d="M38 31v10m0 0l-3.5-3.5M38 41l3.5-3.5"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div className="bu-config-io-card-body">
              <h4 className="bu-config-io-card-title">
                {hasSavedConfig ? "Download current configuration" : "Download starter Excel"}
              </h4>
              <p className="bu-config-io-card-desc">
                {hasSavedConfig
                  ? `Pre-filled with ${buName}'s current values. Edit any row you want to change, save, then upload it back.`
                  : `Canonical job families and supervisors listed for reference. Fill the Value column for the rows that apply to ${buName}.`}
              </p>
            </div>
            <button
              type="button"
              className="bu-config-io-card-btn bu-config-io-card-btn--download"
              onClick={() => void handleDownload()}
            >
              <svg viewBox="0 0 16 16" fill="none" aria-hidden>
                <path
                  d="M8 2v9m0 0l-3-3m3 3l3-3M3 14h10"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              Download Excel
            </button>
          </div>

          {/* Step 2: Upload (drag and drop) */}
          <div
            className={`bu-config-io-card bu-config-io-card--upload${
              isDraggingFile ? " bu-config-io-card--dragging" : ""
            }`}
            role="button"
            tabIndex={0}
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") fileInputRef.current?.click();
            }}
            onDragEnter={(e) => {
              e.preventDefault();
              setIsDraggingFile(true);
            }}
            onDragOver={(e) => {
              e.preventDefault();
            }}
            onDragLeave={() => setIsDraggingFile(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDraggingFile(false);
              handleDroppedFile(e.dataTransfer.files?.[0]);
            }}
          >
            <div className="bu-config-io-card-step">Step 2</div>
            <div className="bu-config-io-card-icon" aria-hidden>
              <svg viewBox="0 0 48 48" fill="none">
                <path
                  d="M16 30L24 22L32 30M24 22V40"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M38 20c3.31 0 6 2.69 6 6 0 2.97-2.16 5.44-5 5.92M10 20c-3.31 0-6 2.69-6 6 0 2.97 2.16 5.44 5 5.92"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
                <path
                  d="M14 22c0-5.52 4.48-10 10-10s10 4.48 10 10"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                />
              </svg>
            </div>
            <div className="bu-config-io-card-body">
              <h4 className="bu-config-io-card-title">
                {isDraggingFile ? "Drop your file" : "Upload edited Excel"}
              </h4>
              <p className="bu-config-io-card-desc">
                Drop your <code>.xlsx</code> file here, or click anywhere in this card to browse.
              </p>
            </div>
            <span className="bu-config-io-card-btn bu-config-io-card-btn--upload">
              <svg viewBox="0 0 16 16" fill="none" aria-hidden>
                <path
                  d="M8 14V5m0 0l-3 3m3-3l3 3M3 2h10"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              Choose file or drop here
            </span>
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx"
              hidden
              onChange={(e) => {
                const file = e.currentTarget.files?.[0];
                e.currentTarget.value = "";
                handleDroppedFile(file);
              }}
            />
          </div>
        </div>

        {importStatus ? (
          <div
            className={`bu-config-import-status${
              importErrors.length > 0 ? " bu-config-import-status--error" : " bu-config-import-status--ok"
            }`}
          >
            <strong>{importStatus}</strong>
            {importErrors.length > 0 ? (
              <ul>
                {importErrors.map((msg, i) => (
                  <li key={i}>{msg}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </section>

      {!hasSavedConfig ? (
        <section className="bu-config-section bu-config-empty">
          <p>
            <strong>No configuration yet.</strong> Download a starter Excel above, fill it in,
            then upload it back. The values will appear here once the file is valid.
          </p>
        </section>
      ) : (
        <>
          {/* Sticky in-panel navigation — 6 sections of the BU configuration. */}
          <nav className="bu-config-toc" aria-label="Configuration sections">
            <span className="bu-config-toc-label">Sections</span>
            <a href="#bu-config-profession" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">1</span>
              Profession Mapping
              <span className="bu-config-toc-count">{professionMappingRows.length}</span>
            </a>
            <a href="#bu-config-activity" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">2</span>
              Activity Mapping
              <span className="bu-config-toc-count">{activityMappingRows.length}</span>
            </a>
            <a href="#bu-config-job-families" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">3</span>
              Job Families
              <span className="bu-config-toc-count">{jobFamilyMappingRows.length}</span>
            </a>
            <a href="#bu-config-ratios" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">4</span>
              Ratios
              <span className="bu-config-toc-count">{ratioRows.length}</span>
            </a>
            <a href="#bu-config-drivers" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">5</span>
              Drivers
              <span className="bu-config-toc-count">{driverRows.length}</span>
            </a>
            <a href="#bu-config-cost-assumptions" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">6</span>
              Cost Assumptions
            </a>
            <a href="#bu-config-saudization" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">7</span>
              Saudization by Family
              <span className="bu-config-toc-count">{saudizationRows.length}</span>
            </a>
            <a href="#bu-config-suppliers" className="bu-config-toc-chip">
              <span className="bu-config-toc-num">8</span>
              Suppliers
              <span className="bu-config-toc-count">{supplierRows.length}</span>
            </a>
          </nav>

          <section className="bu-config-section" id="bu-config-profession">
            <h3>
              <span className="bu-config-section-num">1</span>
              Profession Mapping
              <span className="bu-config-section-count">{professionMappingRows.length} entries</span>
            </h3>
            <div className="bu-config-table-scroll">
              <table className="bu-config-table">
                <thead>
                  <tr>
                    <th>Profession (in payroll)</th>
                    <th>Standardized Profession</th>
                  </tr>
                </thead>
                <tbody>
                  {professionMappingRows.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="bu-config-empty-row">
                        No profession mapping configured.
                      </td>
                    </tr>
                  ) : (
                    professionMappingRows.map(([raw, std]) => (
                      <tr key={raw}>
                        <td>{raw}</td>
                        <td className="bu-config-active">{std}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="bu-config-section" id="bu-config-activity">
            <h3>
              <span className="bu-config-section-num">2</span>
              Activity Mapping
              <span className="bu-config-section-count">{activityMappingRows.length} entries</span>
            </h3>
            <div className="bu-config-table-scroll">
              <table className="bu-config-table">
                <thead>
                  <tr>
                    <th>Activity (in payroll)</th>
                    <th>Standardized Activity</th>
                  </tr>
                </thead>
                <tbody>
                  {activityMappingRows.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="bu-config-empty-row">
                        No activity mapping configured.
                      </td>
                    </tr>
                  ) : (
                    activityMappingRows.map(([raw, std]) => (
                      <tr key={raw}>
                        <td>{raw}</td>
                        <td className="bu-config-active">{std}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="bu-config-section" id="bu-config-job-families">
            <h3>
              <span className="bu-config-section-num">3</span>
              Job Families
              <span className="bu-config-section-count">{jobFamilyMappingRows.length} mappings · {outsourceabilityRows.length} families</span>
            </h3>
            <div className="bu-config-table-scroll">
              <table className="bu-config-table">
                <thead>
                  <tr>
                    <th>Activity · Profession</th>
                    <th>Job Family</th>
                    <th>Outsourceability</th>
                    <th>Max outsourced share</th>
                  </tr>
                </thead>
                <tbody>
                  {jobFamilyMappingRows.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="bu-config-empty-row">
                        No job-family mapping configured.
                      </td>
                    </tr>
                  ) : (
                    jobFamilyMappingRows.map(([pair, family]) => (
                      <tr key={pair}>
                        <td>{pair}</td>
                        <td className="bu-config-active">{family}</td>
                        <td className="bu-config-active">
                          {config.outsourceability_overrides[family] ?? ""}
                        </td>
                        <td className="bu-config-active">
                          {config.max_outsourced_share?.[family] != null
                            ? `${Math.round((config.max_outsourced_share[family] ?? 0) * 100)}%`
                            : ""}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="bu-config-section" id="bu-config-ratios">
            <h3>
              <span className="bu-config-section-num">4</span>
              Ratios (one per N driver workers)
              <span className="bu-config-section-count">{ratioRows.length} job families</span>
            </h3>
            <table className="bu-config-table">
              <thead>
                <tr>
                  <th>Job family</th>
                  <th>Value</th>
                </tr>
              </thead>
              <tbody>
                {ratioRows.length === 0 ? (
                  <tr>
                    <td colSpan={2} className="bu-config-empty-row">
                      No ratios configured.
                    </td>
                  </tr>
                ) : (
                  ratioRows.map(([family, value]) => (
                    <tr key={family}>
                      <td>{family}</td>
                      <td className="bu-config-active">{value}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>

          <section className="bu-config-section" id="bu-config-drivers">
            <h3>
              <span className="bu-config-section-num">5</span>
              Drivers
              <span className="bu-config-section-count">{driverRows.length} job families</span>
            </h3>
            <table className="bu-config-table">
              <thead>
                <tr>
                  <th>Job family</th>
                  <th>Activity</th>
                  <th>Profession</th>
                </tr>
              </thead>
              <tbody>
                {driverRows.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="bu-config-empty-row">
                      No drivers configured.
                    </td>
                  </tr>
                ) : (
                  driverRows.flatMap(([family, entries]) =>
                    entries.map((entry, idx) => (
                      <tr key={`${family}-${idx}`}>
                        <td>{idx === 0 ? family : ""}</td>
                        <td>{entry.activity}</td>
                        <td>{entry.profession}</td>
                      </tr>
                    ))
                  )
                )}
              </tbody>
            </table>
          </section>

          <section className="bu-config-section" id="bu-config-cost-assumptions">
            <h3>
              <span className="bu-config-section-num">6</span>
              Cost Assumptions
            </h3>
            <table className="bu-config-table">
              <thead>
                <tr>
                  <th>Knob</th>
                  <th>Value</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Saudi Labor Fully Loaded Cost Premium</td>
                  <td className="bu-config-active">
                    {config.saudi_cost_premium != null
                      ? `${Math.round((config.saudi_cost_premium - 1) * 100)}% more than non-Saudi`
                      : "Not set (tool default 20%)"}
                  </td>
                </tr>
                <tr>
                  <td>Non-Saudi saving (families with no non-Saudis)</td>
                  <td className="bu-config-active">
                    {config.non_saudi_saving != null
                      ? `${Math.round(config.non_saudi_saving * 100)}% cheaper than a Saudi`
                      : `Not set (tool default ${Math.round(DEFAULT_NON_SAUDI_SAVING * 100)}%)`}
                  </td>
                </tr>
                <tr>
                  <td>Outsourcing saving (families with no outsourced workers)</td>
                  <td className="bu-config-active">
                    {config.outsourcing_saving != null
                      ? `${Math.round(config.outsourcing_saving * 100)}% cheaper than a Saudi`
                      : `Not set (tool default ${Math.round(DEFAULT_OUTSOURCING_SAVING * 100)}%)`}
                  </td>
                </tr>
                <tr>
                  <td>Outsource cost discount</td>
                  <td className="bu-config-active">
                    {config.outsource_cost_discount != null
                      ? `${(config.outsource_cost_discount * 100).toFixed(0)}% cheaper than non-Saudi in-house`
                      : "Not set"}
                  </td>
                </tr>
                <tr>
                  <td>Default supplier insurance</td>
                  <td className="bu-config-active">
                    {config.default_supplier_insurance != null
                      ? `SAR ${config.default_supplier_insurance.toLocaleString("en-US")} per worker per month`
                      : `Not set (tool default SAR ${DEFAULT_SUPPLIER_INSURANCE})`}
                  </td>
                </tr>
              </tbody>
            </table>
          </section>

          <section className="bu-config-section" id="bu-config-saudization">
            <h3>
              <span className="bu-config-section-num">7</span>
              Saudization by Job Family
              <span className="bu-config-section-count">
                {saudizationRows.length} field{saudizationRows.length === 1 ? "" : "s"} on the Inputs screen
              </span>
            </h3>
            <p className="bu-config-hint">
              {saudizationIsConfigured
                ? "These families get their own Saudization field on the Inputs screen, with this starting minimum. To change the list, edit the Excel's \"Saudization by Family\" sheet (Show in tool = Yes / No) and upload it again."
                : "This configuration doesn't choose the families yet, so the Inputs screen shows the tool's default three. Download the Excel to choose your own in the \"Saudization by Family\" sheet."}
            </p>
            <table className="bu-config-table">
              <thead>
                <tr>
                  <th>Job family</th>
                  <th>Starting minimum</th>
                </tr>
              </thead>
              <tbody>
                {saudizationRows.length === 0 ? (
                  <tr>
                    <td colSpan={2} className="bu-config-empty-row">
                      No families selected. Only the overall Saudization rate applies.
                    </td>
                  </tr>
                ) : (
                  saudizationRows.map((row) => (
                    <tr key={row.family}>
                      <td>{saudizationFieldLabel(row.family)}</td>
                      <td className="bu-config-active">
                        {row.defaultRate > 0 ? `${Math.round(row.defaultRate * 1000) / 10}%` : "No minimum (0%)"}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>

          <section className="bu-config-section" id="bu-config-suppliers">
            <h3>
              <span className="bu-config-section-num">8</span>
              Suppliers
              <span className="bu-config-section-count">
                {supplierRows.length} supplier{supplierRows.length === 1 ? "" : "s"}
              </span>
            </h3>
            <p className="bu-config-hint">
              Terms per manpower supplier, matched to the payroll's Sponser column. A filled amount replaces
              the payroll rows' own amount for that supplier; a blank one keeps the rows' amounts. Monthly SAR
              per worker. When neither gives an insurance amount (for example the payroll shows an insurance
              class), the default supplier insurance applies (SAR {defaultInsurance.toLocaleString("en-US")}, in
              Cost Assumptions).
            </p>
            <table className="bu-config-table">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th>Service charge</th>
                  <th>Insurance</th>
                  <th>Risk</th>
                  <th>Contract end</th>
                </tr>
              </thead>
              <tbody>
                {supplierRows.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="bu-config-empty-row">
                      No suppliers listed: each outsourced worker's payroll row applies, else the default
                      supplier insurance.
                    </td>
                  </tr>
                ) : (
                  supplierRows.map((row) => (
                    <tr key={row.supplier}>
                      <td>{row.supplier}</td>
                      <td className="bu-config-active">{((value: number | null | undefined) => (value === null || value === undefined ? "Payroll row" : `SAR ${value.toLocaleString("en-US")}`))(row.service_charge)}</td>
                      <td className="bu-config-active">{row.insurance === null || row.insurance === undefined ? `Payroll row, else SAR ${defaultInsurance.toLocaleString("en-US")}` : `SAR ${row.insurance.toLocaleString("en-US")}`}</td>
                      <td className="bu-config-active">
                        {row.risk === null || row.risk === undefined ? "Overall risk factor" : `${Math.round(row.risk * 100)}%`}
                      </td>
                      <td className="bu-config-active">{row.contract_end ?? "-"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
