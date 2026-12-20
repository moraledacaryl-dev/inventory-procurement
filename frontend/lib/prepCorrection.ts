export type PrepActuals = {
  actual_servings: number;
  ingredients: { name: string; quantity: number; unit: string }[];
  lot_evidence?: string;
  notes?: string;
};

export type PrepCorrection = {
  reason: string;
  requested_by: string;
  requested_at: string;
  revision: { actuals: PrepActuals; submitted_by: string; submitted_at: string } | null;
};
