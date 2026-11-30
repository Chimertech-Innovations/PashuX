/**
 * New Zealand NAIT & DairyNZ Livestock Utilities
 * 
 * 1. 15-digit NAIT RFID:
 *    Standard format: 982 000356 101 or 3-digit country/manufacturer code + 12-digit animal ID.
 *    Formats tag string or numeric string into `XXX XXXXXX XXX` (15 digits with spaces).
 * 
 * 2. DairyNZ 1-10 BCS Scale:
 *    - Alert threshold: If score < 3.0, trigger "Statutory Welfare Alert (<3.0)".
 * 
 * 3. NZ Breeds:
 *    KiwiCross, Holstein-Friesian (NZ), Jersey (NZ).
 * 
 * 4. Withholding Notice:
 *    "Milk Withholding: 48h (Do Not Dump to Vat)" on treated cattle.
 */

/**
 * Format an ID or generate a deterministic 15-digit NAIT RFID standard (e.g. 982 000990 123456)
 */
export function formatNaitRfid(rawId?: string): string {
  if (!rawId) return '982 000990 123456';

  // If it's already a 15-digit NAIT format
  const digitsOnly = rawId.replace(/[^0-9]/g, '');
  if (digitsOnly.length === 15) {
    return `${digitsOnly.slice(0, 3)} ${digitsOnly.slice(3, 9)} ${digitsOnly.slice(9, 15)}`;
  }

  // Derive a deterministic full 15-digit NAIT RFID (e.g. 982 000990 123456)
  let hash1 = 0;
  let hash2 = 5381;
  const str = String(rawId || '321');
  for (let i = 0; i < str.length; i++) {
    const char = str.charCodeAt(i);
    hash1 = ((hash1 << 5) - hash1 + char) | 0;
    hash2 = (((hash2 << 5) + hash2) + char) | 0;
  }
  const midNum = (Math.abs(hash1) % 900000) + 100000; // 6 digits
  const lastNum = (Math.abs(hash2) % 900000) + 100000; // 6 digits

  const midStr = String(midNum).padStart(6, '0');
  const lastStr = String(lastNum).padStart(6, '0');

  return `982 ${midStr} ${lastStr}`;
}

/**
 * Format NAIT RFID string with spaces: e.g. "982 000990 123456"
 */
export function toNaitRfidDisplay(id?: string): string {
  if (!id) return '982 000990 123456';
  const cleaned = id.replace(/[^0-9]/g, '');
  if (cleaned.length === 15) {
    return `${cleaned.slice(0, 3)} ${cleaned.slice(3, 9)} ${cleaned.slice(9, 15)}`;
  }
  return formatNaitRfid(id);
}

/**
 * DairyNZ BCS Evaluation (1 - 10 Scale)
 */
export interface DairyNZBcsEvaluation {
  score: number;
  isWelfareAlert: boolean; // < 3.0
  conditionLabel: string;
  badgeClass: string;
  color: string;
}

export function evaluateDairyNZBcs(bcsScore?: number): DairyNZBcsEvaluation {
  const score = bcsScore !== undefined && bcsScore !== null ? Number(bcsScore) : 0;
  const isWelfareAlert = score > 0 && score < 3.0;

  let conditionLabel = 'N/A';
  let badgeClass = 'badge-grey';
  let color = '#94a3b8';

  if (score <= 0) {
    conditionLabel = 'Pending Video Scan';
    badgeClass = 'badge-grey';
    color = '#94a3b8';
  } else if (score < 3.0) {
    conditionLabel = 'Statutory Welfare Alert (<3.0) - Severely Underconditioned';
    badgeClass = 'bg-rose-100 border-rose-300 text-rose-800 font-black';
    color = '#ef4444';
  } else if (score < 4.0) {
    conditionLabel = 'Thin (Pre-Calving Risk)';
    badgeClass = 'badge-amber';
    color = '#f59e0b';
  } else if (score <= 5.5) {
    conditionLabel = 'Target Calving / Mating Range (DairyNZ Ideal)';
    badgeClass = 'badge-green';
    color = '#10b981';
  } else if (score <= 6.5) {
    conditionLabel = 'Moderate / Good Condition';
    badgeClass = 'badge-green';
    color = '#10b981';
  } else if (score <= 7.5) {
    conditionLabel = 'Fleshy / High Condition';
    badgeClass = 'badge-amber';
    color = '#f59e0b';
  } else {
    conditionLabel = 'Overconditioned (Risk of Metabolic Disease)';
    badgeClass = 'badge-red';
    color = '#ef4444';
  }

  return {
    score,
    isWelfareAlert,
    conditionLabel,
    badgeClass,
    color,
  };
}

/**
 * Check if cow is under treatment / has disease requiring milk withholding
 */
export function isCowTreated(healthStatus?: string, disease?: string): boolean {
  const text = `${healthStatus || ''} ${disease || ''}`.toLowerCase();
  if (!text.trim()) return false;
  // If healthy or no visible issues, not treated
  if (text.includes('healthy') || text.includes('no visible') || text.includes('pending') || text.includes('unknown')) {
    return false;
  }
  // Clinical conditions or explicit treatment
  return ['mastitis', 'treated', 'treatment', 'infection', 'lumpy', 'antibiotic', 'sick', 'fever', 'foot', 'disease'].some(k => text.includes(k));
}

export const MILK_WITHHOLDING_NOTICE = 'Milk Withholding: 48h (Do Not Dump to Vat)';
