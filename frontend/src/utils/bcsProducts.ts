import type { Product } from '@/types';

export interface BCSRecommendationResult {
  products: Product[];
  guidance: string;
}

export function getBCSProductRecommendations(
  score: number,
  allProducts: Product[]
): BCSRecommendationResult {
  if (score <= 0) {
    return { products: [], guidance: 'Invalid subject or image.' };
  }

  // DairyNZ 1–10 Scale Calibration:
  // Under 3.0: Statutory Welfare Alert (<3.0) - urgent weight gain & parasite screening
  if (score < 3.0) {
    const prods = allProducts.filter(p =>
      p.id === 'VDS1-503-A01-500G' || p.name.toLowerCase().includes('nutrakine gain')
    );
    return {
      products: prods.length > 0 ? prods : allProducts.filter(p => p.name.toLowerCase().includes('gain')).slice(0, 1),
      guidance: 'DairyNZ <3.0 (Statutory Welfare Alert): Urgent high-energy feeding, parasite screening & veterinary review.',
    };
  }

  // DairyNZ 3.0 - 4.0: Lean / Thin (Pre-calving recovery)
  if (score < 4.5) {
    const prods = allProducts.filter(p =>
      ['VDS1-503-A01-500G', 'VDS1-509-A01-001L', 'VDS1-507-A01-300G'].includes(p.id) ||
      ['nutrakine gain', 'liver tonic', 'phos+'].some(k => p.name.toLowerCase().includes(k))
    );
    return {
      products: prods,
      guidance: 'DairyNZ 3.0–4.0 (Thin): NutraKine Gain energy supplementation + Liver Tonic to support recovery.',
    };
  }

  // DairyNZ 4.5 - 5.5: DairyNZ Target Calving / Mating Range (Ideal)
  if (score <= 6.0) {
    const prods = allProducts.filter(p =>
      ['VDS1-502-A01-500G', 'VDS1-501-A01-500G', 'VDS1-505-A01-005L', 'VDS1-506-A01-500M'].includes(p.id) ||
      ['milk booster', 'fertility booster', 'calcdex'].some(k => p.name.toLowerCase().includes(k))
    );
    return {
      products: prods,
      guidance: 'DairyNZ 4.5–5.5 (Target Range): Milk Booster, Fertility Booster or Calcdex based on lactation stage.',
    };
  }

  // DairyNZ 6.0 - 7.5: High condition
  if (score <= 7.5) {
    return {
      products: [],
      guidance: 'DairyNZ 6.0–7.5 (Fleshy): Maintain maintenance diet; avoid excess grain/starch feeding.',
    };
  }

  // DairyNZ > 7.5: Overconditioned
  return {
    products: [],
    guidance: 'DairyNZ >7.5 (Overconditioned): Ration restriction advised; monitor for metabolic disorders at calving.',
  };
}
