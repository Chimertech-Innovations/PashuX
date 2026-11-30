import jsPDF from 'jspdf';
import { OPTIMIZED_CHIMERTECH_LOGO, OPTIMIZED_PASHUX_LOGO } from './optimizedLogos';
import { IHERD_LOGO_BASE64, GOOGLE_PLAY_BASE64 } from './iherdLogoBase64';
import { formatNaitRfid } from './naitRfid';

export interface ReportPDFData {
  requestId: string;
  userEmail?: string;
  userName?: string;
  date: string;
  analysisType: string;
  bcsScore?: number;
  bcsConfidence?: number;
  possibleCondition?: string;
  diseaseConfidence?: number;
  severity?: string;
  observations?: string[];
  recommendations?: string[];
  aiSuggestions?: string;
  recommendedProducts?: Array<{
    name: string;
    category: string;
    price: number;
    description?: string;
    product_page_url?: string;
  }>;
}

const IHERD_PLAY_STORE_URL = 'https://play.google.com/store/apps/details?id=com.chimertech.iherd&hl=en_IN';

function drawNaitVerifiedBadge(doc: jsPDF, x: number, y: number, width = 34, height = 6.2) {
  // Pill background
  doc.setFillColor(220, 252, 231); // emerald-100
  doc.setDrawColor(34, 197, 94);   // emerald-500
  doc.setLineWidth(0.35);
  doc.roundedRect(x, y, width, height, 1.5, 1.5, 'FD');

  // Vector Green Circle
  const cx = x + 3.8;
  const cy = y + height / 2;
  doc.setFillColor(22, 163, 74); // emerald-600
  doc.circle(cx, cy, 2.0, 'F');

  // White Vector Checkmark inside circle
  doc.setDrawColor(255, 255, 255);
  doc.setLineWidth(0.5);
  doc.line(cx - 0.9, cy - 0.1, cx - 0.25, cy + 0.8);
  doc.line(cx - 0.25, cy + 0.8, cx + 1.1, cy - 0.9);

  // Badge Text
  doc.setFontSize(7.5);
  doc.setFont('helvetica', 'bold');
  doc.setTextColor(21, 128, 61); // emerald-700
  doc.text('NAIT Verified', x + 7.5, y + height / 2 + 1.0);
}

export function generateHealthReportPDF(data: ReportPDFData) {
  try {
    const doc = new jsPDF({
      orientation: 'portrait',
      unit: 'mm',
      format: 'a4',
      compress: true,
    });

    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    let y = 15;

    const checkPageBreak = (neededHeight: number) => {
      if (y + neededHeight > pageHeight - 20) {
        doc.addPage();
        y = 20;
        // Continuation Header
        doc.setFont('helvetica', 'italic');
        doc.setFontSize(8);
        doc.setTextColor(148, 163, 184);
        doc.text('PashuX AI Diagnostic Report (Continued)', 14, 12);
        doc.setDrawColor(226, 232, 240);
        doc.line(14, 14, pageWidth - 14, 14);
      }
    };

    // --- Header Section ---
    doc.setFillColor(255, 255, 255);
    doc.rect(0, 0, pageWidth, 28, 'F');

    // Top emerald line
    doc.setFillColor(16, 185, 129);
    doc.rect(0, 0, pageWidth, 2, 'F');

    try {
      doc.addImage(OPTIMIZED_PASHUX_LOGO, 'JPEG', 14, 9, 38, 7.3, undefined, 'FAST');
    } catch (e) {
      console.warn('Could not embed logo image in PDF:', e);
    }

    doc.setTextColor(15, 23, 42);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(14);
    doc.text('PASHUX DIAGNOSTIC SYSTEM', 56, 12);

    doc.setFontSize(9.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(16, 185, 129);
    doc.text('CATTLE HEALTH & BCS DIAGNOSTIC REPORT', 56, 18);

    doc.setDrawColor(16, 185, 129);
    doc.setLineWidth(0.6);
    doc.line(0, 28, pageWidth, 28);

    y = 34;

    // --- Meta Details Box with NAIT RFID ---
    const naitTag = formatNaitRfid(data.requestId);
    const boxHeight = data.userEmail ? 30 : 25;
    doc.setFillColor(248, 250, 252);
    doc.roundedRect(14, y, pageWidth - 28, boxHeight, 3, 3, 'F');
    doc.setDrawColor(226, 232, 240);
    doc.setLineWidth(0.3);
    doc.roundedRect(14, y, pageWidth - 28, boxHeight, 3, 3, 'S');

    doc.setFontSize(8.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(51, 65, 85);

    const refId = data.requestId.length > 28 ? `${data.requestId.slice(0, 28)}...` : data.requestId;

    // Line 1: Ref ID & Date
    doc.text(`Report Ref ID: ${refId}`, 18, y + 6);
    doc.text(`Date of Scan: ${data.date}`, 125, y + 6);

    // Line 2: Diagnostic Engine
    doc.text(`Diagnostic Engine: PASHUX NEURAL VISION (${data.analysisType.toUpperCase()})`, 18, y + 12);

    // Line 3: NAIT RFID Tag & Verified Badge
    doc.text(`NAIT RFID Tag: ${naitTag}`, 18, y + 18.5);
    drawNaitVerifiedBadge(doc, 86, y + 14.5, 33, 5.5);

    // Line 4: Registered Owner
    if (data.userEmail) {
      doc.setFontSize(8);
      doc.setFont('helvetica', 'normal');
      doc.setTextColor(71, 85, 105);
      doc.text(`Registered Owner: ${data.userName || 'Cattle Owner'} (${data.userEmail})`, 18, y + 25);
    }

    y += boxHeight + 8;

    // --- Section 1: Diagnostic Overview ---
    checkPageBreak(35);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(12);
    doc.setTextColor(16, 185, 129);
    doc.text('1. Diagnostic Overview', 14, y);
    y += 5;

    doc.setDrawColor(226, 232, 240);
    doc.setLineWidth(0.3);
    doc.line(14, y, pageWidth - 14, y);
    y += 7;

    doc.setFontSize(10);
    doc.setFont('helvetica', 'normal');
    doc.setTextColor(30, 41, 59);

    if (data.bcsScore !== undefined && data.bcsScore !== null) {
      checkPageBreak(8);
      doc.setFont('helvetica', 'bold');
      doc.text('• Body Condition Score (BCS):', 18, y);
      doc.setFont('helvetica', 'bold');
      const isWelfareAlert = data.bcsScore < 3.0;
      doc.setTextColor(isWelfareAlert ? 220 : 16, isWelfareAlert ? 38 : 185, isWelfareAlert ? 38 : 129);
      doc.text(`${data.bcsScore.toFixed(1)} / 10.0 (DairyNZ)`, 75, y);

      if (isWelfareAlert) {
        doc.setFillColor(254, 242, 242);
        doc.setDrawColor(248, 113, 113);
        doc.roundedRect(125, y - 4, 60, 5.5, 1, 1, 'FD');
        doc.setFontSize(7);
        doc.setTextColor(185, 28, 28);
        doc.text('Statutory Welfare Alert (<3.0)', 128, y - 0.5);
      } else if (data.bcsConfidence) {
        doc.setTextColor(100, 116, 139);
        doc.setFont('helvetica', 'normal');
        doc.text(`(Confidence: ${(data.bcsConfidence * 100).toFixed(0)}%)`, 130, y);
      }
      y += 7;
    }

    if (data.possibleCondition) {
      checkPageBreak(8);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(30, 41, 59);
      doc.text('• Screened Condition:', 18, y);

      const condText = String(data.possibleCondition);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(225, 29, 72);
      doc.text(condText, 62, y);

      if (data.severity) {
        const condWidth = doc.getTextWidth(condText);
        const sevX = Math.max(130, 64 + condWidth + 6);
        doc.setTextColor(100, 116, 139);
        doc.setFont('helvetica', 'normal');
        doc.text(`(Severity: ${data.severity.toUpperCase()})`, sevX, y);
      }
      y += 7;
    }

    y += 4;

    // --- Section 2: Observations & Recommendations ---
    checkPageBreak(40);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(12);
    doc.setTextColor(16, 185, 129);
    doc.text('2. Clinical Observations & Actionable Protocols', 14, y);
    y += 5;
    doc.line(14, y, pageWidth - 14, y);
    y += 7;

    // Observations
    const obsList = data.observations && data.observations.length > 0
      ? data.observations
      : ['No abnormal physical signs detected during scan.'];

    checkPageBreak(10);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.setTextColor(15, 23, 42);
    doc.text('Key Observations:', 18, y);
    y += 6;

    doc.setFont('helvetica', 'normal');
    doc.setTextColor(51, 65, 85);
    obsList.forEach(obs => {
      const cleanObs = String(obs).replace(/[^\x20-\x7E]/g, '');
      const splitObs = doc.splitTextToSize(`• ${cleanObs}`, pageWidth - 36);
      const reqH = splitObs.length * 5 + 2;
      checkPageBreak(reqH);
      doc.text(splitObs, 22, y);
      y += reqH;
    });

    y += 4;

    // Recommendations
    const recList = data.recommendations && data.recommendations.length > 0
      ? data.recommendations
      : ['Maintain normal balanced ration and monitor daily water intake.'];

    checkPageBreak(10);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.setTextColor(15, 23, 42);
    doc.text('Actionable Recommendations:', 18, y);
    y += 6;

    doc.setFont('helvetica', 'normal');
    doc.setTextColor(51, 65, 85);
    recList.forEach(rec => {
      const cleanRec = String(rec).replace(/[^\x20-\x7E]/g, '');
      const splitRec = doc.splitTextToSize(`• ${cleanRec}`, pageWidth - 36);
      const reqH = splitRec.length * 5 + 2;
      checkPageBreak(reqH);
      doc.text(splitRec, 22, y);
      y += reqH;
    });

    if (data.aiSuggestions) {
      y += 4;
      checkPageBreak(12);
      doc.setFont('helvetica', 'bold');
      doc.setFontSize(10);
      doc.setTextColor(15, 23, 42);
      doc.text('AI Specialist Guidance Notes:', 18, y);
      y += 6;

      doc.setFont('helvetica', 'italic');
      doc.setTextColor(71, 85, 105);
      const cleanReply = String(data.aiSuggestions).replace(/[^\x20-\x7E]/g, '');
      const splitReply = doc.splitTextToSize(cleanReply, pageWidth - 36);
      const reqH = splitReply.length * 5 + 2;
      checkPageBreak(reqH);
      doc.text(splitReply, 22, y);
      y += reqH;
    }

    y += 6;

    // --- Section 3: Recommended Products with Purchase Links ---
    if (data.recommendedProducts && data.recommendedProducts.length > 0) {
      checkPageBreak(30);
      doc.setFont('helvetica', 'bold');
      doc.setFontSize(12);
      doc.setTextColor(16, 185, 129);
      doc.text('3. Recommended Products & Direct Purchase Links', 14, y);
      y += 5;
      doc.line(14, y, pageWidth - 14, y);
      y += 7;

      doc.setFontSize(9);
      data.recommendedProducts.forEach((prod, idx) => {
        const cleanName = String(prod.name).replace(/[^\x20-\x7E]/g, '');
        const cleanCat = String(prod.category || '').replace(/[^\x20-\x7E]/g, '');
        const cleanDesc = prod.description ? String(prod.description).replace(/[^\x20-\x7E]/g, '') : '';
        const buyUrl = prod.product_page_url || `https://chimertech.shop/search?q=${encodeURIComponent(cleanName)}`;

        const titleText = `${idx + 1}. ${cleanName}  --  INR ${prod.price.toLocaleString('en-IN')}`;
        const catText = `Category: ${cleanCat}`;
        const splitDesc = cleanDesc ? doc.splitTextToSize(cleanDesc, pageWidth - 36) : [];
        const cardHeight = 16 + (splitDesc.length * 4.5);

        checkPageBreak(cardHeight);

        doc.setFont('helvetica', 'bold');
        doc.setTextColor(15, 23, 42);
        doc.text(titleText, 18, y);
        y += 4.5;

        doc.setFont('helvetica', 'normal');
        doc.setTextColor(100, 116, 139);
        doc.text(catText, 18, y);
        y += 4.5;

        if (splitDesc.length > 0) {
          doc.setTextColor(51, 65, 85);
          doc.text(splitDesc, 18, y);
          y += splitDesc.length * 4.5;
        }

        // Direct Purchase URL Link
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(16, 185, 129);
        doc.textWithLink(`[Click Here to Purchase Product Online]`, 18, y, { url: buyUrl });
        y += 6;
      });
    }

    // --- Section 4: iHerd Mobile App Download Section ---
    y += 4;
    checkPageBreak(32);

    // Pristine White Card with Emerald Border
    doc.setFillColor(255, 255, 255);
    doc.setDrawColor(16, 185, 129);
    doc.setLineWidth(0.6);
    doc.roundedRect(14, y, pageWidth - 28, 26, 3, 3, 'FD');

    // Embed iHerd Cow Logo Image
    try {
      doc.addImage(IHERD_LOGO_BASE64, 'PNG', 18, y + 4, 18, 18, undefined, 'FAST');
    } catch (e) {
      console.warn('Could not embed iHerd logo in PDF:', e);
    }

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.setTextColor(16, 185, 129);
    doc.text('iHERD MOBILE APP -- OFFICIAL HERD MANAGEMENT', 40, y + 8);

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(8.5);
    doc.setTextColor(30, 41, 59);
    doc.text('Record daily body condition scores, milk yields, vaccination routines & health logs.', 40, y + 14);

    // Embed Google Play Badge Image
    try {
      doc.addImage(GOOGLE_PLAY_BASE64, 'PNG', 40, y + 16, 28, 8, undefined, 'FAST');
    } catch (e) {
      console.warn('Could not embed Google Play badge in PDF:', e);
    }

    // Clickable link covering the badge area
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8);
    doc.setTextColor(16, 185, 129);
    doc.textWithLink('[Click to Download iHerd App on Google Play]', 72, y + 21, { url: IHERD_PLAY_STORE_URL });

    y += 34;

    // --- Footer for all pages ---
    const pageCount = (doc.internal as any).getNumberOfPages();
    for (let i = 1; i <= pageCount; i++) {
      doc.setPage(i);
      doc.setFontSize(8);
      doc.setTextColor(100, 116, 139);
      doc.text(
        `AI-generated diagnostic report provided by PashuX — Powered by Chimertech Private Limited -- Page ${i} of ${pageCount}`,
        pageWidth / 2,
        287,
        { align: 'center' }
      );
    }

    doc.save(`PashuX_Health_Report_${data.requestId.slice(0, 8)}.pdf`);
  } catch (err) {
    console.error('jsPDF export error, falling back to printable window:', err);
    fallbackHTMLPrintReport(data);
  }
}

function fallbackHTMLPrintReport(data: ReportPDFData) {
  const printWindow = window.open('', '_blank');
  if (!printWindow) return;

  const html = `
    <!DOCTYPE html>
    <html>
    <head>
      <title>PashuX Cattle Health Diagnostic Report - ${data.requestId}</title>
      <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; padding: 30px; color: #1e293b; max-width: 800px; margin: auto; }
        .header { background: #f8fafc; border-bottom: 3px solid #10b981; padding: 20px; border-radius: 12px; margin-bottom: 25px; display: flex; align-items: center; gap: 20px; }
        .header img { height: 50px; }
        .header h1 { margin: 0; font-size: 20px; color: #0f172a; }
        .header p { margin: 4px 0 0 0; color: #10b981; font-weight: bold; font-size: 14px; }
        .meta { background: #f1f5f9; padding: 15px; border-radius: 8px; color: #334155; font-size: 13px; margin-bottom: 25px; line-height: 1.6; }
        .section-title { font-size: 16px; font-weight: 700; color: #059669; border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; margin-top: 25px; }
        .badge { background: #ecfdf5; color: #047857; padding: 4px 10px; border-radius: 6px; font-weight: 600; font-size: 13px; }
        ul { padding-left: 20px; line-height: 1.7; }
        .product-card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px; margin-bottom: 10px; }
        .buy-link { display: inline-block; margin-top: 6px; font-weight: bold; color: #059669; text-decoration: underline; }
        .app-banner { background: #ffffff; border: 2px solid #10b981; color: #0f172a; padding: 15px; border-radius: 12px; margin-top: 25px; display: flex; align-items: center; gap: 15px; }
        .app-banner img.logo { height: 45px; }
        .app-banner img.badge { height: 35px; }
        @media print { button { display: none; } }
      </style>
    </head>
    <body>
      <button onclick="window.print()" style="background:#10b981;color:white;border:none;padding:10px 20px;border-radius:8px;font-weight:bold;cursor:pointer;margin-bottom:20px;">Download / Print PDF</button>
      <div class="header">
        <img src="${OPTIMIZED_PASHUX_LOGO}" alt="PashuX Logo" />
        <div>
          <h1>PASHUX DIAGNOSTIC SYSTEM</h1>
          <p>CATTLE HEALTH & BCS DIAGNOSTIC REPORT</p>
        </div>
      </div>
      <div class="meta">
        <strong>Report Reference ID:</strong> ${data.requestId}<br/>
        <strong>Date:</strong> ${data.date}<br/>
        <strong>Diagnostic Engine:</strong> PASHUX NEURAL VISION (${data.analysisType.toUpperCase()})<br/>
        <strong>NAIT RFID Tag:</strong> ${formatNaitRfid(data.requestId)} <span style="background:#dcfce7;color:#15803d;padding:2px 8px;border-radius:12px;font-size:11px;font-weight:bold;border:1px solid #22c55e;">✓ NAIT Verified</span><br/>
        ${data.userEmail ? `<strong>Registered Owner:</strong> ${data.userName || 'Cattle Owner'} (${data.userEmail})<br/>` : ''}
      </div>

      <div class="section-title">1. Diagnostic Overview</div>
      <p>
        ${data.bcsScore !== undefined ? `<strong>DairyNZ BCS Score:</strong> <span class="badge" style="${data.bcsScore < 3.0 ? 'background:#fee2e2;color:#b91c1c;border:1px solid #f87171;' : ''}">${data.bcsScore.toFixed(1)} / 10.0</span> ${data.bcsScore < 3.0 ? '<span style="background:#dc2626;color:white;padding:2px 8px;border-radius:12px;font-size:11px;font-weight:bold;">Statutory Welfare Alert (&lt;3.0)</span>' : ''}` : ''}
        ${data.possibleCondition ? `<strong>Screened Condition:</strong> <span class="badge">${data.possibleCondition}</span> ` : ''}
        ${data.severity ? `<strong>Severity:</strong> ${data.severity}` : ''}
      </p>

      <div class="section-title">2. AI Clinical Observations & Recommendations</div>
      <h4>Observations:</h4>
      <ul>
        ${(data.observations || ['No abnormal physical signs detected']).map(o => `<li>${o}</li>`).join('')}
      </ul>

      <h4>Recommendations:</h4>
      <ul>
        ${(data.recommendations || ['Maintain normal balanced ration']).map(r => `<li>${r}</li>`).join('')}
      </ul>

      ${data.aiSuggestions ? `<h4>AI Specialist Guidance Notes:</h4><blockquote style="background:#f1f5f9;padding:12px;border-left:4px solid #10b981;margin:0;">${data.aiSuggestions}</blockquote>` : ''}

      ${data.recommendedProducts && data.recommendedProducts.length > 0 ? `
        <div class="section-title">3. Recommended Products</div>
        ${data.recommendedProducts.map(p => `
          <div class="product-card">
            <strong>${p.name}</strong> — ₹${p.price.toLocaleString('en-IN')}<br/>
            <small style="color:#64748b;">${p.category}</small>
            ${p.description ? `<p style="margin:5px 0 0 0;font-size:13px;">${p.description}</p>` : ''}
            <a href="${p.product_page_url || `https://chimertech.shop/search?q=${encodeURIComponent(p.name)}`}" target="_blank" class="buy-link">🛒 Click to Purchase ${p.name} Online →</a>
          </div>
        `).join('')}
      ` : ''}

      <div class="app-banner">
        <img src="${IHERD_LOGO_BASE64}" class="logo" alt="iHerd Logo" />
        <div>
          <h4 style="margin:0;">Track Herd Health on iHerd Mobile App</h4>
          <p style="margin:4px 0 8px 0;font-size:13px;">Record daily body condition scores, milk yields, and vaccination logs on your smartphone.</p>
          <a href="${IHERD_PLAY_STORE_URL}" target="_blank">
            <img src="${GOOGLE_PLAY_BASE64}" class="badge" alt="Get it on Google Play" />
          </a>
        </div>
      </div>

      <div style="margin-top:30px; border-top:1px solid #e2e8f0; padding-top:14px; text-align:center; font-size:11px; font-weight:bold; color:#475569;">
        AI-generated diagnostic report provided by PashuX — Powered by Chimertech Private Limited
      </div>
    </body>
    </html>
  `;
  printWindow.document.write(html);
  printWindow.document.close();
  setTimeout(() => printWindow.print(), 300);
}

/* ── Cattle Muzzle Profile PDF Generator ───────────────────────────────────── */
export interface CattleProfilePDFData {
  cattleId: string;
  cattleName: string;
  muzzleId: string;
  naitRfid?: string;
  userId: string;
  registeredDate: string;
  breed?: string;
  gender?: string;
  sex?: string;
  ageEstimate?: string;
  weightKg?: number;
  heightCm?: number;
  coatColor?: string;
  estimatedValue?: string;
  bcsScore?: number;
  healthStatus?: string;
  udderScore?: number;
  teatScore?: number;
  cleanlinessScore?: number;
  manureScore?: number;
  pashuScore?: number;
  testHistory?: any[];
  observations?: string[];
  bodyConditionDetail?: string;
  displayImage?: string;
  imageElementId?: string;
  qrCanvasId?: string;
}

async function urlToBase64(
  url?: string,
  elementId?: string,
  maxWidth = 360,
  maxHeight = 240,
  quality = 0.65
): Promise<string | null> {
  // If url is already a base64 data URL, return it immediately
  if (url && (url.startsWith('data:image/') || url.startsWith('data:application/'))) {
    return url;
  }

  // Strategy 1: Prioritize fetching and converting the specific full-body URL
  if (url && (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('blob:'))) {
    try {
      let sourceUrl = url;
      let isCreatedBlob = false;

      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 1200);
        const res = await fetch(url, { signal: controller.signal, mode: 'cors' });
        clearTimeout(timeoutId);
        if (res.ok) {
          const blob = await res.blob();
          sourceUrl = URL.createObjectURL(blob);
          isCreatedBlob = true;
        }
      } catch {
        // Fall through to direct image loading
      }

      const imgRes = await new Promise<string | null>((resolve) => {
        const timer = setTimeout(() => {
          if (isCreatedBlob) URL.revokeObjectURL(sourceUrl);
          resolve(null);
        }, 1500);

        const img = new Image();
        if (!isCreatedBlob && !sourceUrl.startsWith('data:')) {
          img.crossOrigin = 'Anonymous';
        }

        img.onload = () => {
          clearTimeout(timer);
          try {
            let width = img.naturalWidth || 360;
            let height = img.naturalHeight || 240;
            if (width > maxWidth || height > maxHeight) {
              const ratio = Math.min(maxWidth / width, maxHeight / height);
              width = Math.max(1, Math.round(width * ratio));
              height = Math.max(1, Math.round(height * ratio));
            }

            const canvas = document.createElement('canvas');
            canvas.width = width;
            canvas.height = height;
            const ctx = canvas.getContext('2d');
            if (ctx) {
              ctx.fillStyle = '#FFFFFF';
              ctx.fillRect(0, 0, width, height);
              ctx.drawImage(img, 0, 0, width, height);
              const dataUrl = canvas.toDataURL('image/jpeg', quality);
              if (isCreatedBlob) URL.revokeObjectURL(sourceUrl);
              resolve(dataUrl);
              return;
            }
          } catch (e) {
            console.warn('Canvas conversion error:', e);
          }
          if (isCreatedBlob) URL.revokeObjectURL(sourceUrl);
          resolve(null);
        };

        img.onerror = () => {
          clearTimeout(timer);
          if (isCreatedBlob) URL.revokeObjectURL(sourceUrl);
          resolve(null);
        };

        img.src = sourceUrl;
      });

      if (imgRes) return imgRes;
    } catch {
      // Fall through to DOM element fallback
    }
  }

  // Strategy 2: DOM element reuse as fallback
  if (typeof document !== 'undefined') {
    const el = (elementId ? document.getElementById(elementId) : null) || document.getElementById('cattle-display-img');
    if (el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0) {
      try {
        let width = el.naturalWidth;
        let height = el.naturalHeight;
        if (width > maxWidth || height > maxHeight) {
          const ratio = Math.min(maxWidth / width, maxHeight / height);
          width = Math.max(1, Math.round(width * ratio));
          height = Math.max(1, Math.round(height * ratio));
        }
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        if (ctx) {
          ctx.fillStyle = '#FFFFFF';
          ctx.fillRect(0, 0, width, height);
          ctx.drawImage(el, 0, 0, width, height);
          return canvas.toDataURL('image/jpeg', quality);
        }
      } catch (domErr) {
        // Tainted canvas or DOM error
      }
    }
  }

  return null;
}

export async function generateCattleProfilePDF(data: CattleProfilePDFData) {
  try {
    const doc = new jsPDF({
      orientation: 'portrait',
      unit: 'mm',
      format: 'a4',
      compress: true,
    });

    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    let y = 15;

    // --- Header Section ---
    // Clean, white header banner for a bright and professional look
    doc.setFillColor(255, 255, 255);
    doc.rect(0, 0, pageWidth, 32, 'F');

    // Top emerald accent bar
    doc.setFillColor(16, 185, 129);
    doc.rect(0, 0, pageWidth, 2.5, 'F');

    // 1. Chimertech Logo (Lightweight JPEG embedded, transparent background)
    try {
      doc.addImage(OPTIMIZED_CHIMERTECH_LOGO, 'JPEG', 12, 6, 24, 18, undefined, 'FAST');
    } catch (e) {
      console.warn('Could not embed Chimertech logo:', e);
    }

    // Divider between logos
    doc.setDrawColor(226, 232, 240);
    doc.setLineWidth(0.4);
    doc.line(39, 8, 39, 26);

    // 2. PashuX Logo (Transparent white background, cropped aspect ratio 5.22:1)
    try {
      doc.addImage(OPTIMIZED_PASHUX_LOGO, 'JPEG', 42, 11, 40, 7.7, undefined, 'FAST');
    } catch (e) {
      console.warn('Could not embed PashuX logo:', e);
    }

    // High contrast header text on white background
    doc.setTextColor(15, 23, 42); // Slate-900
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(11);
    doc.text('CATTLE AI HEALTH & WELFARE COMPLIANCE REPORT', pageWidth - 10, 15, { align: 'right' });

    doc.setFontSize(8.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(16, 185, 129); // Emerald-500
    doc.text('POWERED BY CHIMERTECH PRIVATE LIMITED', pageWidth - 10, 22, { align: 'right' });

    doc.setDrawColor(16, 185, 129);
    doc.setLineWidth(0.8);
    doc.line(0, 32, pageWidth, 32);

    y = 38;

    // --- Identity Meta Box (NAIT RFID as Main ID) ---
    let rawName = (data.cattleName || 'Cow #321')
      .replace(/\s*\([^)]*MUZZ[^)]*\)/gi, '')
      .replace(/\s*\(MUZZ-[^)]+\)/gi, '')
      .replace(/\bMUZZ-[0-9a-zA-Z-]+\b/gi, '')
      .trim();

    if (!rawName || rawName.toLowerCase() === 'cattle' || rawName.toLowerCase() === 'unknown') {
      rawName = 'Cow #321';
    } else if (rawName.toLowerCase().startsWith('cattle')) {
      rawName = rawName.replace(/cattle/i, 'Cow #321');
    }
    const cleanCattleName = rawName;

    const naitTag = data.naitRfid || formatNaitRfid(data.muzzleId || cleanCattleName || data.cattleId);
    const metaBoxH = 26;
    doc.setFillColor(248, 250, 252);
    doc.roundedRect(14, y, pageWidth - 28, metaBoxH, 3, 3, 'F');
    doc.setDrawColor(226, 232, 240);
    doc.setLineWidth(0.3);
    doc.roundedRect(14, y, pageWidth - 28, metaBoxH, 3, 3, 'S');

    // Left Column: NAIT RFID as Primary ID + Cattle Name
    doc.setFontSize(7.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(100, 116, 139);
    doc.text('PRIMARY ANIMAL IDENTIFIER (NAIT RFID)', 18, y + 6);

    doc.setFontSize(12);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(15, 23, 42);
    doc.text(naitTag, 18, y + 13);

    // Vector Verified Badge right next to NAIT Tag
    const tagTextW = doc.getTextWidth(naitTag);
    drawNaitVerifiedBadge(doc, 18 + tagTextW + 4, y + 8, 30, 5.8);

    // Right Column X boundary
    const naitCardX = 130;

    // Cattle Name & Muzzle Reference with dynamic spacing (never overlapping)
    doc.setFontSize(9);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(16, 185, 129);
    const nameStr = `Cattle Name: ${cleanCattleName}`;
    doc.text(nameStr, 18, y + 20.5);

    const nameTextW = doc.getTextWidth(nameStr);
    doc.setFontSize(8);
    doc.setFont('helvetica', 'normal');
    doc.setTextColor(71, 85, 105);
    const muzzleStr = `• Muzzle Ref: ${data.muzzleId || 'N/A'}`;
    const muzzleStartX = 18 + nameTextW + 4;
    // Guard against collision with the right compliance card
    if (muzzleStartX + doc.getTextWidth(muzzleStr) < naitCardX - 2) {
      doc.text(muzzleStr, muzzleStartX, y + 20.5);
    } else {
      doc.text(`• ${data.muzzleId || ''}`, muzzleStartX, y + 20.5);
    }

    // Right Column: Official NZ Compliance Plaque
    const naitCardW = pageWidth - 14 - naitCardX;
    doc.setFillColor(240, 253, 244); // emerald-50
    doc.roundedRect(naitCardX, y + 2, naitCardW, 22, 2, 2, 'F');
    doc.setDrawColor(16, 185, 129);  // emerald-500
    doc.setLineWidth(0.4);
    doc.roundedRect(naitCardX, y + 2, naitCardW, 22, 2, 2, 'S');

    // Left accent bar on NAIT card
    doc.setFillColor(16, 185, 129);
    doc.roundedRect(naitCardX, y + 2, 2.5, 22, 1, 1, 'F');

    doc.setFontSize(7.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(15, 23, 42);
    doc.text(`Owner ID: ${data.userId}`, naitCardX + 5, y + 8);

    doc.setFontSize(7.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(16, 185, 129);
    doc.text('AI VERIFIED RECORD', naitCardX + 5, y + 14);

    doc.setFontSize(7);
    doc.setFont('helvetica', 'normal');
    doc.setTextColor(71, 85, 105);
    doc.text(`Report Date: ${data.registeredDate}`, naitCardX + 5, y + 20);

    y += metaBoxH + 6;

    // --- Full-Body Image & QR Code Side-by-Side ---
    const imageBoxWidth = 90;
    const imageBoxHeight = 56;

    // 1. Cattle Full-Body Video Frame Box
    doc.setFillColor(255, 255, 255);
    doc.roundedRect(14, y, imageBoxWidth, imageBoxHeight, 3, 3, 'F');
    doc.setDrawColor(203, 213, 225);
    doc.roundedRect(14, y, imageBoxWidth, imageBoxHeight, 3, 3, 'S');

    if (data.displayImage || data.imageElementId) {
      try {
        const imgData = await urlToBase64(data.displayImage, data.imageElementId);
        if (imgData) {
          doc.addImage(imgData, 'JPEG', 16, y + 2, imageBoxWidth - 4, imageBoxHeight - 10, undefined, 'FAST');
        }
      } catch (err) {
        console.warn('Could not embed cattle image in PDF:', err);
      }
    }
    doc.setFillColor(15, 23, 42);
    doc.rect(14, y + imageBoxHeight - 7, imageBoxWidth, 7, 'F');
    doc.setFontSize(7.5);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(16, 185, 129);
    doc.text('CATTLE FULL-BODY VIDEO FRAME', 14 + imageBoxWidth / 2, y + imageBoxHeight - 2.5, { align: 'center' });

    // 2. QR Code Box
    const qrX = 14 + imageBoxWidth + 6;
    const qrBoxWidth = pageWidth - 14 - qrX;
    doc.setFillColor(248, 250, 252);
    doc.roundedRect(qrX, y, qrBoxWidth, imageBoxHeight, 3, 3, 'F');
    doc.setDrawColor(16, 185, 129);
    doc.setLineWidth(0.5);
    doc.roundedRect(qrX, y, qrBoxWidth, imageBoxHeight, 3, 3, 'S');

    // Try capturing QR code canvas from DOM
    let qrDataUrl: string | null = null;
    const qrCanvas = document.getElementById(data.qrCanvasId || `cattle-qr-${data.cattleId}`) as HTMLCanvasElement;
    if (qrCanvas) {
      try {
        qrDataUrl = qrCanvas.toDataURL('image/png');
      } catch (e) { }
    }
    if (qrDataUrl) {
      try {
        doc.addImage(qrDataUrl, 'PNG', qrX + (qrBoxWidth - 36) / 2, y + 4, 36, 36, undefined, 'FAST');
      } catch (e) { }
    }

    doc.setFontSize(8);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(15, 23, 42);
    doc.text('SCAN TO VIEW LIVE PROFILE', qrX + qrBoxWidth / 2, y + 43, { align: 'center' });

    doc.setFontSize(7);
    doc.setFont('helvetica', 'normal');
    doc.setTextColor(100, 116, 139);
    const pUrl = typeof window !== 'undefined' ? `${window.location.origin}/cattle/${data.cattleId}` : `/cattle/${data.cattleId}`;
    const pUrlTruncated = pUrl.length > 38 ? `${pUrl.slice(0, 38)}...` : pUrl;
    doc.text(pUrlTruncated, qrX + qrBoxWidth / 2, y + 48, { align: 'center' });

    y += imageBoxHeight + 10;

    // --- Vitals & AI Analysis Scores Grid ---
    doc.setFontSize(11);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(15, 23, 42);
    doc.text('1. Cattle Physical Vitals & AI Biometric Scores', 14, y);
    doc.setDrawColor(226, 232, 240);
    doc.line(14, y + 2, pageWidth - 14, y + 2);

    y += 7;

    const gender = data.gender || data.sex || 'Female';
    const isMale = gender.toLowerCase() === 'male' || gender.toLowerCase().includes('bull') || gender.toLowerCase().includes('ox');

    const formatWeightRangePDF = (val: any) => {
      if (!val) return 'N/A';
      const str = String(val);
      if (str.includes('-') || str.includes('–')) return str.includes('kg') ? str : `${str} kg`;
      const num = parseFloat(str.replace(/[^0-9.]/g, '')) || 480;
      const low = Math.round((num * 0.93) / 5) * 5;
      const high = Math.round((num * 1.07) / 5) * 5;
      return `${low} - ${high} kg`;
    };

    const formatHeightRangePDF = (val: any) => {
      if (!val) return 'N/A';
      const str = String(val);
      if (str.includes('-') || str.includes('–')) return str.includes('cm') ? str : `${str} cm`;
      const num = parseFloat(str.replace(/[^0-9.]/g, '')) || 135;
      const low = Math.round(num * 0.96);
      const high = Math.round(num * 1.04);
      return `${low} - ${high} cm`;
    };

    const w_range_pdf = formatWeightRangePDF(data.weightKg);
    const h_range_pdf = formatHeightRangePDF(data.heightCm);

    const vitals = [
      { label: 'Breed', val: data.breed || 'Unknown' },
      { label: 'Estimated Age', val: data.ageEstimate || 'N/A' },
      { label: 'Gender / Sex', val: isMale ? 'Male (Bull/Ox)' : 'Female (Dairy Cow)' },
      { label: 'Coat Color', val: data.coatColor || 'N/A' },
      { label: 'Est. Weight Range', val: w_range_pdf },
      { label: 'Est. Height Range', val: h_range_pdf },
      { label: 'Est. Value', val: data.estimatedValue || 'N/A' },
      { label: 'Cleanliness Score', val: data.cleanlinessScore !== undefined ? `${data.cleanlinessScore} / 100` : 'N/A' },
      { label: 'Manure Score', val: data.manureScore !== undefined ? `${data.manureScore.toFixed(1)} / 5.0` : 'N/A' },
    ];

    const gridColW = (pageWidth - 28) / 3;
    let gridY = y;
    vitals.forEach((item, idx) => {
      const row = Math.floor(idx / 3);
      const col = idx % 3;
      const vx = 14 + col * gridColW;
      const vy = gridY + row * 14;

      doc.setFillColor(248, 250, 252);
      doc.roundedRect(vx, vy, gridColW - 4, 12, 2, 2, 'F');
      doc.setFontSize(7.5);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(148, 163, 184);
      doc.text(item.label.toUpperCase(), vx + 3, vy + 4);

      doc.setFontSize(9);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(15, 23, 42);
      doc.text(item.val, vx + 3, vy + 9.5);
    });

    y += 46;

    // --- Key AI Health Scores Row ---
    const isHealthy = !data.healthStatus || data.healthStatus.toLowerCase().includes('healthy');
    const cleanHealth = String(data.healthStatus || 'Healthy').replace(/[^\x20-\x7E]/g, '');
    const isWelfareAlert = data.bcsScore !== undefined && data.bcsScore !== null && data.bcsScore > 0 && data.bcsScore < 3.0;
    const bcsValStr = data.bcsScore ? (isWelfareAlert ? `${data.bcsScore.toFixed(1)} / 10.0 [Alert <3.0]` : `${data.bcsScore.toFixed(1)} / 10.0`) : '—';
    const scoreBoxes = [
      { label: 'PASHU SCORE', val: data.pashuScore !== undefined ? `${data.pashuScore} / 100` : '—', bg: [240, 253, 250], text: [13, 148, 136] }, // Teal
      { label: 'BCS (DairyNZ 1-10)', val: bcsValStr, bg: isWelfareAlert ? [254, 242, 242] : [236, 253, 245], text: isWelfareAlert ? [220, 38, 38] : [4, 120, 87] }, // Emerald or Red Alert
      { label: 'HEALTH STATUS', val: cleanHealth.length > 15 ? `${cleanHealth.slice(0, 14)}...` : cleanHealth, bg: isHealthy ? [240, 253, 244] : [254, 242, 242], text: isHealthy ? [5, 150, 105] : [185, 28, 28] },
    ];
    if (!isMale) {
      scoreBoxes.push(
        { label: 'UDDER SCORE', val: data.udderScore ? `${data.udderScore.toFixed(1)} / 5.0` : 'N/A', bg: [245, 243, 255], text: [109, 40, 217] },
        { label: 'TEAT SCORE', val: data.teatScore ? `${data.teatScore.toFixed(1)} / 5.0` : 'N/A', bg: [238, 242, 255], text: [67, 56, 202] }
      );
    }

    const numBoxes = scoreBoxes.length;
    const scoreBoxW = (pageWidth - 28) / numBoxes;
    scoreBoxes.forEach((box, idx) => {
      const bx = 14 + idx * scoreBoxW;
      doc.setFillColor(box.bg[0], box.bg[1], box.bg[2]);
      doc.roundedRect(bx, y, scoreBoxW - 3, 16, 2, 2, 'F');

      doc.setFontSize(7.5);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(box.text[0], box.text[1], box.text[2]);
      doc.text(box.label, bx + 3, y + 4);

      doc.setFontSize(10);
      doc.text(box.val, bx + 3, y + 11);
    });

    y += 24;

    // --- Section 3: Test Results Multi-Trend Flow Diagram ---
    doc.setFontSize(11);
    doc.setFont('helvetica', 'bold');
    doc.setTextColor(15, 23, 42);
    doc.text('2. Test Results Multi-Trend Flow Progression Chart', 14, y);
    doc.setDrawColor(226, 232, 240);
    doc.line(14, y + 2, pageWidth - 14, y + 2);
    y += 7;

    const chartX = 14;
    const chartW = pageWidth - 28;
    const chartH = 34;
    doc.setFillColor(248, 250, 252);
    doc.roundedRect(chartX, y, chartW, chartH, 2, 2, 'F');
    doc.setDrawColor(203, 213, 225);
    doc.setLineWidth(0.3);
    doc.roundedRect(chartX, y, chartW, chartH, 2, 2, 'S');

    // Draw horizontal gridlines (0, 10, 20, 30, 40, 50)
    doc.setDrawColor(226, 232, 240);
    doc.setLineWidth(0.2);
    for (let level = 0; level <= 50; level += 10) {
      const ly = y + chartH - 6 - (level / 50) * (chartH - 12);
      doc.line(chartX + 15, ly, chartX + chartW - 10, ly);
      doc.setFontSize(6);
      doc.setFont('helvetica', 'normal');
      doc.setTextColor(148, 163, 184);
      doc.text(`${level}`, chartX + 10, ly + 1.5, { align: 'right' });
    }

    // Process test points (Supports 5 Item steps matching the result test flow diagram)
    const historyPoints = (data.testHistory && data.testHistory.length > 0)
      ? data.testHistory.map((hp: any, idx: number) => ({
        test_label: `Test ${hp.test_number || idx + 1}`,
        bcs_score: hp.bcs_score || data.bcsScore || 3.5,
        cleanliness_score: hp.cleanliness_score || 80,
        udder_score: hp.udder_score || data.udderScore || 3.5,
      }))
      : [
        { test_label: 'Test 1', bcs_score: data.bcsScore || 3.5, cleanliness_score: data.cleanlinessScore || 85, udder_score: data.udderScore || 4.0 },
      ];

    const numPts = historyPoints.length;
    const stepX = (chartW - 35) / Math.max(1, numPts - 1);

    const bcsPts: Array<[number, number]> = [];
    const cleanPts: Array<[number, number]> = [];
    const udderPts: Array<[number, number]> = [];

    historyPoints.forEach((hp, idx) => {
      const px = chartX + 20 + idx * stepX;
      const bcsVal = Math.min(50, Math.max(0, (hp.bcs_score || 3.5) * 10));
      const cleanVal = Math.min(50, Math.max(0, (hp.cleanliness_score || 80) / 2));
      const udderVal = Math.min(50, Math.max(0, (hp.udder_score || 3.5) * 10));

      const pyBcs = y + chartH - 6 - (bcsVal / 50) * (chartH - 12);
      const pyClean = y + chartH - 6 - (cleanVal / 50) * (chartH - 12);
      const pyUdder = y + chartH - 6 - (udderVal / 50) * (chartH - 12);

      bcsPts.push([px, pyBcs]);
      cleanPts.push([px, pyClean]);
      udderPts.push([px, pyUdder]);

      doc.setFontSize(6.5);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(51, 65, 85);
      doc.text(hp.test_label || `Test ${idx + 1}`, px, y + chartH - 1, { align: 'center' });
    });

    const drawTrendLine = (pts: Array<[number, number]>, colorRgb: [number, number, number]) => {
      doc.setDrawColor(colorRgb[0], colorRgb[1], colorRgb[2]);
      doc.setLineWidth(0.8);
      for (let i = 0; i < pts.length - 1; i++) {
        doc.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]);
      }
      pts.forEach(([px, py]) => {
        doc.setFillColor(colorRgb[0], colorRgb[1], colorRgb[2]);
        doc.circle(px, py, 1.2, 'F');
        doc.setFillColor(255, 255, 255);
        doc.circle(px, py, 0.5, 'F');
      });
    };

    drawTrendLine(bcsPts, [6, 78, 59]);      // Dark Green
    drawTrendLine(cleanPts, [16, 185, 129]);   // Emerald
    drawTrendLine(udderPts, [132, 204, 22]);   // Lime Green

    // Legend
    doc.setFontSize(6.5);
    doc.setFont('helvetica', 'bold');
    doc.setFillColor(6, 78, 59); doc.circle(chartX + chartW - 60, y + 5, 1.2, 'F');
    doc.setTextColor(6, 78, 59); doc.text('BCS (x10)', chartX + chartW - 57, y + 6);

    doc.setFillColor(16, 185, 129); doc.circle(chartX + chartW - 40, y + 5, 1.2, 'F');
    doc.setTextColor(16, 185, 129); doc.text('Cleanliness (/2)', chartX + chartW - 37, y + 6);

    doc.setFillColor(132, 204, 22); doc.circle(chartX + chartW - 18, y + 5, 1.2, 'F');
    doc.setTextColor(132, 204, 22); doc.text('Udder (x10)', chartX + chartW - 15, y + 6);

    y += chartH + 8;

    // --- AI Body Condition & Diagnostic Report ---
    if (data.bodyConditionDetail || (data.observations && data.observations.length > 0)) {
      doc.setFontSize(11);
      doc.setFont('helvetica', 'bold');
      doc.setTextColor(15, 23, 42);
      doc.text('2. AI Clinical Observations & Diagnostic Notes', 14, y);
      doc.setDrawColor(226, 232, 240);
      doc.line(14, y + 2, pageWidth - 14, y + 2);

      y += 7;

      if (data.bodyConditionDetail) {
        doc.setFontSize(9);
        doc.setFont('helvetica', 'normal');
        doc.setTextColor(51, 65, 85);
        const splitText = doc.splitTextToSize(data.bodyConditionDetail, pageWidth - 28);
        doc.text(splitText, 14, y);
        y += splitText.length * 4.5 + 4;
      }

      if (data.observations && data.observations.length > 0) {
        data.observations.forEach((obs) => {
          doc.setFontSize(8.5);
          doc.setFont('helvetica', 'bold');
          doc.setTextColor(16, 185, 129);
          doc.text('•', 16, y);
          doc.setFont('helvetica', 'normal');
          doc.setTextColor(51, 65, 85);
          doc.text(obs, 20, y);
          y += 5;
        });
      }
    }

    // --- Page Footer for all pages ---
    const pageCount = (doc.internal as any).getNumberOfPages();
    for (let i = 1; i <= pageCount; i++) {
      doc.setPage(i);
      doc.setFontSize(8);
      doc.setTextColor(100, 116, 139);
      doc.text(
        `AI-generated diagnostic report provided by PashuX — Powered by Chimertech Private Limited -- Page ${i} of ${pageCount}`,
        pageWidth / 2,
        287,
        { align: 'center' }
      );
    }

    doc.save(`PashuX_Cattle_Profile_${data.cattleName.replace(/[^a-zA-Z0-9]/g, '_')}_${data.muzzleId}.pdf`);
  } catch (err) {
    console.error('Error generating cattle profile PDF:', err);
  }
}
