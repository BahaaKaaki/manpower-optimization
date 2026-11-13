// Tier 5.user-defined family specs

export type ActivityProfession = { activity: string; profession: string };

export type OutsourceabilityKind =
  | "Fully Outsourceable"
  | "Partially Outsourceable"
  | "Not Outsourceable";

export type PartialKind = "percent" | "fixed" | "driver";

export type PartialConfig = {
  kind: PartialKind;
  percent?: number | null;
  fixed_count?: number | null;
  driver_activity?: string | null;
  driver_profession?: string | null;
  max_ratio?: string | null;
};

export type CustomFamilyCosts = {
  saudi_inhouse: number;
  non_saudi_inhouse: number;
  outsourced: number;
};

export type CustomFamilySpec = {
  family_name: string;
  outsourceability: OutsourceabilityKind;
  source_pairs: ActivityProfession[];
  partial_config?: PartialConfig | null;
  costs?: CustomFamilyCosts | null;
};

export type UnmappedPair = { activity: string; profession: string; count: number };

export type OptimizationMode = "current" | "target";

export type Settings = {
  enforce_saudization: boolean;
  saudization_rate: number;
  can_reduce_current_saudi: boolean;
  // Dynamic Saudi protection 0.0–1.0 (overrides can_reduce_current_saudi when set).
  // 1.0 = protect all current Saudis; 0.0 = allow full reduction; in between = partial.
  protect_current_saudi_percent: number | null;
  risk_factor: number;
  negotiated_rates: boolean;
  negotiated_insurance_cost: number;
  negotiated_service_margin: number;
  protect_tenured_inhouse: boolean;
  tenure_threshold_years: number;
  // Per-family Saudization minimums {job family: 0-1}. Which families get a field comes
  // from the BU configuration Excel ("Saudization by Family" sheet); see
  // utils/saudization.ts. Replaces the three fixed Engineer / Sales / Management rates.
  family_saudization_rates: Record<string, number>;
  // Per-family rules from the BU configuration ("Protection and Risk" sheet), sent as is.
  family_protection: Record<string, FamilyProtection>;
  family_risk_factors: Record<string, number>;
  protect_high_performers: boolean;
  high_performer_threshold: number;
  saudi_cost_premium: number;
  outsource_cost_discount: number | null;
  max_ratio_overrides: Record<string, string>;
  optimization_mode: OptimizationMode;
  target_headcounts: Record<string, number>;
  // R6: per-(family, activity) target plan for target mode. Source of truth for
  // each family's total headcount (= sum of its activity cells) and the
  // driver recompute. Keyed family -> activity -> count.
  target_activity_splits: Record<string, Record<string, number>>;
  custom_families: CustomFamilySpec[];
  // The active BU's code, recorded in the export's Summary sheet.
  bu_code?: string | null;
};

export type FamilySummary = {
  family_name: string;
  current_headcount: number;
  outsourceability: string;
  current_inhouse?: number;
  current_saudi?: number;
};

// One "Extra Cost ..." column found in the uploaded payroll (generic / future cost item).
export type ExtraCostColumn = {
  column: string;
  employees_with_value: number;
  monthly_total: number;
  non_numeric_cells: number;
};

export type ExtraCostColumns = {
  inhouse: ExtraCostColumn[];
  subcontractor: ExtraCostColumn[];
};

// Standard cost columns the payroll lacks (they count as 0), per sheet.
export type CostColumnCheck = {
  expected: number;
  missing: string[];
  // Subcontractor only: where insurance comes from.
  insurance?: "column" | "empty" | "missing";
  // Outsourced workers whose insurance fell back to the supplier default (no amount in their
  // row or in the Suppliers / Insurers sheets).
  insurance_defaulted?: number;
};

export type CostColumnChecks = {
  inhouse?: CostColumnCheck;
  subcontractor?: CostColumnCheck;
};

export type InfeasibilityReason = { family: string | null; message: string };

// Suppliers / Insurers sheets in the payroll workbook.
export type SupplierRow = {
  supplier: string;
  workers: number;
  service_charge: number;
  insurance: number;
  risk: number | null;
  contract_end: string | null;
  in_sheet: boolean;
};

export type SupplierSummaryData = {
  has_suppliers_sheet: boolean;
  has_insurers_sheet: boolean;
  suppliers: SupplierRow[];
  unlisted_suppliers: string[];
  unused_suppliers: string[];
  unlisted_insurers: string[];
  unused_insurers: string[];
  warnings: string[];
};

export type UploadResponse = {
  filename: string;
  job_family_count: number;
  inhouse_count: number;
  subcontractor_count: number;
  service_fee_column?: string | null;
  tenure_source_column?: string | null;
  model_input_count?: number;
  model_input?: Record<string, unknown>[];
  unmapped_pairs?: UnmappedPair[];
  workbook_pairs?: ActivityProfession[];
  has_performance_column?: boolean;
  // R6: current per-(family, activity) headcounts, used to pre-fill the
  // target-mode activity inputs. Keyed family -> activity -> count.
  family_activity_breakdown?: Record<string, Record<string, number>>;
  families?: FamilySummary[];
  extra_cost_columns?: ExtraCostColumns;
  cost_columns?: CostColumnChecks;
  suppliers?: SupplierSummaryData;
  // Rows left out because their Location / Working in or Profession is blank.
  incomplete_rows?: { inhouse: number; subcontractor: number };
};

export type OptimizationSummary = {
  current_payroll_cost?: number;
  optimized_payroll?: number;
  optimized_savings?: number;
  optimization_mode?: OptimizationMode;
  target_headcount_total?: number;
  final_scenario_label?: string;
  total_cost: number;
  total_saudi_final: number;
  total_non_saudi_final: number;
  total_outsourced_final: number;
  total_employees_final: number;
  saudization_achieved: number;
  optimization_status: string;
  total_cost_saudi: number;
  total_cost_non_saudi: number;
  total_cost_outsourced: number;
};

export type OptimizationMetadata = {
  current_payroll_cost?: number;
  optimized_payroll?: number;
  optimized_savings?: number;
  optimization_status?: string;
  final_scenario_label?: string;
  tenure_constraint_active?: boolean;
  risk_formula?: string;
  extra_cost_columns?: { inhouse: string[]; subcontractor: string[] };
  missing_cost_columns?: { inhouse?: string[]; subcontractor?: string[] };
  // Non-empty when the rules can't all be met (the results then show today's mix).
  infeasibility_reasons?: InfeasibilityReason[];
};

export type OptimizationResponse = {
  metadata: OptimizationMetadata;
  summary: OptimizationSummary;
  results: Record<string, number | string>[];
  model_processing: Record<string, number | string | null>[];
  audit?: Record<string, number | string | boolean | null>[];
  // Per family and supplier: workers, today's charge, max charge, headroom.
  supplier_headroom?: Record<string, number | string | null>[];
  // Per family: today's mix vs the recommendation, cost, saving, and whether outsourcing
  // costs more than in-house staff at payroll prices (the "Family Changes" export sheet).
  family_changes?: Record<string, number | string | null>[];
};

export type TargetSplitResponse = {
  metadata: Record<string, number | string | boolean>;
  rows: Record<string, unknown>[];
  model_processing: Record<string, number | string | null>[];
};

export type AppStage =
  | "home"
  | "bu-selection"
  | "upload"
  | "mode"
  | "ready"
  | "results";

export type BusinessUnitCode =
  | "MGIC"
  | "UAAC"
  | "FAST"
  | "SACODECO"
  | "SPHINX"
  | "PREMCO_PRECAST"
  | "PREMCO_READY_MIX"
  | "BAHRA_STEEL"
  | "UCC";

export type BusinessUnit = {
  code: BusinessUnitCode;
  name: string;
  logoSrc?: string;
  active: boolean;
};

export type BUConfiguration = {
  // Mapping pipeline overrides (new this MR — were hardcoded in mappings.py before)
  profession_mapping?: Record<string, string>;
  activity_mapping?: Record<string, string>;
  job_family_mapping?: Record<string, string>;
  // Per-family / per-supervisor constraints
  outsourceability_overrides: Record<string, string>;
  ratio_overrides: Record<string, string>;
  driver_overrides: Record<string, ActivityProfession[]>;
  // Cost assumptions (back to BU layer this MR)
  saudi_cost_premium: number | null;
  outsource_cost_discount: number | null;
  // "Saudization by Family" sheet: families that get a Saudization field on the Inputs
  // screen, in order, with their starting minimum. Missing/null = the default three.
  saudization_families?: SaudizationFamily[] | null;
  // "Protection and Risk" sheet.
  family_protection?: Record<string, FamilyProtection>;
  family_risk_factors?: Record<string, number>;
};

export type SaudizationFamily = { family: string; rate: number };

export type FamilyProtection = "keep_inhouse" | "keep_saudis" | "freeze";

export const FAMILY_PROTECTION_LABELS: Record<FamilyProtection, string> = {
  keep_inhouse: "Keep in-house",
  keep_saudis: "Keep Saudis",
  freeze: "Freeze",
};

export type FamilyRules = {
  protection: Record<string, FamilyProtection>;
  risk: Record<string, number>;
};
export type DetailTab = "insights" | "families" | "target" | "audit";

export type AssumptionsCatalog = {
  outsourceability_rules: {
    description: string;
    categories: Record<string, string>;
    rules_by_family: Record<string, string>;
  };
  special_profession_rules: Array<{
    families: string[];
    rule: string;
    description: string;
    applies_to_categories: string[];
    implemented_in: string;
  }>;
  maximum_ratio_rules: {
    description: string;
    rules_by_family: Record<string, string>;
  };
  default_optimization_settings: Array<{
    key: string;
    default: number | boolean;
    unit: string;
    description: string;
  }>;
  cost_assumptions: Array<{
    name: string;
    value: string;
    description: string;
    implemented_in: string;
  }>;
  input_format: {
    required_sheets: string[];
    required_inhouse_columns: string[];
    required_subcontractor_columns: string[];
    nationality_detection: string;
    tenure_detection: string;
  };
  risk_formula: {
    formula: string;
    description: string;
    edge_case_risk_zero: string;
  };
};

export type BusyAction = "upload" | "target" | "optimize" | null;

export type ChartItem = {
  label: string;
  value: number;
  color: string;
  displayValue: string;
};
