/**
 * Dependency-free PDF 1.4 generator for Dataset Version Comparison reports.
 * Builds a valid multi-page A4 PDF with exact byte-offset xref table.
 */

function toAscii(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/\u2014/g, '--')
    .replace(/\u2013/g, '-')
    .replace(/\u2212/g, '-')
    .replace(/\u2192/g, '->')
    .replace(/\u0394/g, 'Delta ')
    .replace(/\u2713/g, '[OK]')
    .replace(/\u26a0/g, '[!]')
    .replace(/\u25b2/g, '+')
    .replace(/\u25bc/g, '-')
    .replace(/\u00b7/g, '|')
    .replace(/[^\x20-\x7E]/g, ' ')
    .trim();
}

function pdfEscape(str) {
  return toAscii(str)
    .replace(/\\/g, '\\\\')
    .replace(/\(/g, '\\(')
    .replace(/\)/g, '\\)');
}

function wrapText(text, maxChars) {
  const clean = toAscii(text);
  if (!clean) return [''];
  const words = clean.split(/\s+/);
  const lines = [];
  let current = '';
  for (const w of words) {
    if (!current) {
      current = w;
    } else if (current.length + 1 + w.length <= maxChars) {
      current += ' ' + w;
    } else {
      lines.push(current);
      current = w;
    }
  }
  if (current) lines.push(current);
  return lines;
}

class PdfBuilder {
  constructor() {
    this.pageW = 595.28;
    this.pageH = 841.89;
    this.margin = 44;
    this.pages = [];
    this.currentOps = [];
    this.y = this.pageH - this.margin;
    this.startPage();
  }

  startPage() {
    if (this.currentOps.length > 0) {
      this.pages.push(this.currentOps.join('\n'));
    }
    this.currentOps = [];
    this.y = this.pageH - this.margin;
  }

  ensureSpace(height) {
    if (this.y - height < this.margin + 24) {
      this.startPage();
      return true;
    }
    return false;
  }

  rect(x, y, w, h, rgbFill, rgbStroke = null) {
    const [r, g, b] = rgbFill;
    this.currentOps.push(`q ${r} ${g} ${b} rg`);
    if (rgbStroke) {
      const [sr, sg, sb] = rgbStroke;
      this.currentOps.push(`${sr} ${sg} ${sb} RG 0.75 w ${x.toFixed(2)} ${y.toFixed(2)} ${w.toFixed(2)} ${h.toFixed(2)} re B Q`);
    } else {
      this.currentOps.push(`${x.toFixed(2)} ${y.toFixed(2)} ${w.toFixed(2)} ${h.toFixed(2)} re f Q`);
    }
  }

  line(x1, y1, x2, y2, rgb = [0.88, 0.91, 0.94], width = 0.75) {
    const [r, g, b] = rgb;
    this.currentOps.push(`q ${r} ${g} ${b} RG ${width} w ${x1.toFixed(2)} ${y1.toFixed(2)} m ${x2.toFixed(2)} ${y2.toFixed(2)} l S Q`);
  }

  text(x, y, str, { font = 'F1', size = 10, color = [0.04, 0.07, 0.13] } = {}) {
    const [r, g, b] = color;
    this.currentOps.push(`BT /${font} ${size} Tf ${r} ${g} ${b} rg 1 0 0 1 ${x.toFixed(2)} ${y.toFixed(2)} Tm (${pdfEscape(str)}) Tj ET`);
  }

  sectionTitle(title) {
    this.ensureSpace(32);
    this.y -= 8;
    this.text(this.margin, this.y, title, { font: 'F2', size: 12, color: [0.06, 0.62, 0.54] });
    this.y -= 6;
    this.line(this.margin, this.y, this.pageW - this.margin, this.y, [0.85, 0.90, 0.93], 0.8);
    this.y -= 14;
  }

  buildBytes() {
    if (this.currentOps.length > 0) {
      this.pages.push(this.currentOps.join('\n'));
      this.currentOps = [];
    }

    const encoder = new TextEncoder();
    const objects = [];
    const addObj = (body) => {
      objects.push(body);
      return objects.length;
    };

    // 1: Catalog, 2: Pages, 3: F1 Helvetica, 4: F2 Helvetica-Bold, 5: F3 Courier
    const catalogId = addObj('');
    const pagesId = addObj('');
    const f1Id = addObj('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>');
    const f2Id = addObj('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>');
    const f3Id = addObj('<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>');

    const pageIds = [];
    for (let i = 0; i < this.pages.length; i++) {
      const contentStr = this.pages[i] +
        `\nBT /F1 8 Tf 0.55 0.62 0.70 rg 1 0 0 1 ${this.margin} 22 Tm (ResearchOS Version Comparison Report | Page ${i + 1} of ${this.pages.length}) Tj ET`;
      const contentBytes = encoder.encode(contentStr);
      const streamId = addObj(`<< /Length ${contentBytes.length} >>\nstream\n${contentStr}\nendstream`);
      const pageId = addObj(
        `<< /Type /Page /Parent ${pagesId} 0 R /MediaBox [0 0 ${this.pageW} ${this.pageH}] ` +
        `/Resources << /Font << /F1 ${f1Id} 0 R /F2 ${f2Id} 0 R /F3 ${f3Id} 0 R >> >> /Contents ${streamId} 0 R >>`
      );
      pageIds.push(pageId);
    }

    objects[catalogId - 1] = `<< /Type /Catalog /Pages ${pagesId} 0 R >>`;
    objects[pagesId - 1] = `<< /Type /Pages /Kids [${pageIds.map(id => `${id} 0 R`).join(' ')}] /Count ${pageIds.length} >>`;

    const chunks = [];
    const header = encoder.encode('%PDF-1.4\n%\xE2\xE3\xCF\xD3\n');
    chunks.push(header);
    let offset = header.length;
    const xrefOffsets = [0];

    for (let i = 0; i < objects.length; i++) {
      xrefOffsets.push(offset);
      const objBytes = encoder.encode(`${i + 1} 0 obj\n${objects[i]}\nendobj\n`);
      chunks.push(objBytes);
      offset += objBytes.length;
    }

    const xrefStart = offset;
    let xref = `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
    for (let i = 1; i < xrefOffsets.length; i++) {
      xref += `${String(xrefOffsets[i]).padStart(10, '0')} 00000 n \n`;
    }
    const trailer = `trailer\n<< /Size ${objects.length + 1} /Root ${catalogId} 0 R >>\nstartxref\n${xrefStart}\n%%EOF\n`;
    chunks.push(encoder.encode(xref + trailer));

    const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
    const out = new Uint8Array(totalLen);
    let pos = 0;
    for (const c of chunks) {
      out.set(c, pos);
      pos += c.length;
    }
    return out;
  }
}

function fmtSigned(val, suffix = '') {
  const num = Number(val) || 0;
  const sign = num > 0 ? '+' : '';
  const body = Math.abs(num) < 1 && num !== 0 ? num.toFixed(1) : String(Math.round(num));
  return `${sign}${body}${suffix}`;
}

export function downloadVersionComparisonPdf({
  datasetName,
  baseVersion,
  compareVersion,
  diffs,
  addedCols = [],
  removedCols = [],
  typeChanges = [],
  pcaDriftList = [],
  maxShift = 0,
  reconstructionMse = null,
}) {
  const pdf = new PdfBuilder();
  const M = pdf.margin;
  const W = pdf.pageW - M * 2;

  // Header banner
  pdf.rect(M, pdf.y - 54, W, 62, [0.05, 0.10, 0.18]);
  pdf.rect(M, pdf.y - 54, 5, 62, [0.06, 0.62, 0.54]);
  pdf.text(M + 16, pdf.y - 16, 'ResearchOS - Dataset Version Comparison Report', { font: 'F2', size: 15, color: [1, 1, 1] });
  pdf.text(M + 16, pdf.y - 34, `Dataset: ${datasetName || 'Dataset'}   |   ${baseVersion.version || 'Base'} vs ${compareVersion.version || 'Compare'}`, { font: 'F1', size: 10, color: [0.80, 0.92, 0.92] });
  pdf.text(M + 16, pdf.y - 47, `Generated: ${new Date().toLocaleString()}`, { font: 'F1', size: 8.5, color: [0.60, 0.72, 0.80] });
  pdf.y -= 74;

  // Summary cards row
  pdf.sectionTitle('Change Summary');
  const cards = [
    { label: 'Row Changes', val: fmtSigned(diffs.rowDiff, ' rows') },
    { label: 'Column Changes', val: fmtSigned(diffs.colDiff, ' cols') },
    { label: 'Quality Delta', val: fmtSigned(diffs.qualityDiff, ' pts') },
    { label: 'Missing Delta', val: fmtSigned(diffs.missingDiff, '%') },
  ];
  const cardW = (W - 18) / 4;
  cards.forEach((c, idx) => {
    const cx = M + idx * (cardW + 6);
    pdf.rect(cx, pdf.y - 42, cardW, 44, [0.97, 0.98, 0.99], [0.88, 0.91, 0.94]);
    pdf.text(cx + 8, pdf.y - 14, c.label.toUpperCase(), { font: 'F2', size: 7.5, color: [0.42, 0.49, 0.58] });
    pdf.text(cx + 8, pdf.y - 31, c.val, { font: 'F3', size: 11, color: [0.04, 0.07, 0.13] });
  });
  pdf.y -= 58;

  // Detailed Diff Table
  pdf.sectionTitle('Detailed Diff');
  const colX = [M, M + 150, M + 275, M + 400];
  pdf.rect(M, pdf.y - 16, W, 20, [0.95, 0.97, 0.99]);
  pdf.text(colX[0] + 6, pdf.y - 10, 'DIMENSION', { font: 'F2', size: 8.5, color: [0.35, 0.42, 0.50] });
  pdf.text(colX[1] + 6, pdf.y - 10, baseVersion.label || baseVersion.version || 'Base', { font: 'F2', size: 8.5, color: [0.35, 0.42, 0.50] });
  pdf.text(colX[2] + 6, pdf.y - 10, compareVersion.label || compareVersion.version || 'Compare', { font: 'F2', size: 8.5, color: [0.35, 0.42, 0.50] });
  pdf.text(colX[3] + 6, pdf.y - 10, 'CHANGE', { font: 'F2', size: 8.5, color: [0.35, 0.42, 0.50] });
  pdf.y -= 24;

  const diffRows = [
    ['Rows', String(baseVersion.rows ?? 0), String(compareVersion.rows ?? 0), fmtSigned(diffs.rowDiff)],
    ['Columns', String(baseVersion.columns ?? 0), String(compareVersion.columns ?? 0), fmtSigned(diffs.colDiff)],
    ['File Size', baseVersion.size || '-', compareVersion.size || '-', '0'],
    ['Missing Values', `${baseVersion.missingValues ?? 0}%`, `${compareVersion.missingValues ?? 0}%`, fmtSigned(diffs.missingDiff, '%')],
    ['Duplicate Records', `${baseVersion.duplicates ?? 0}%`, `${compareVersion.duplicates ?? 0}%`, fmtSigned(diffs.dupDiff, '%')],
    ['Quality Score', String(baseVersion.qualityScore ?? 100), String(compareVersion.qualityScore ?? 100), fmtSigned(diffs.qualityDiff)],
    ['Author', baseVersion.author || 'You', compareVersion.author || 'You', '-'],
  ];

  for (const row of diffRows) {
    pdf.ensureSpace(20);
    pdf.text(colX[0] + 6, pdf.y, row[0], { font: 'F2', size: 9 });
    pdf.text(colX[1] + 6, pdf.y, row[1].slice(0, 22), { font: 'F3', size: 9, color: [0.25, 0.31, 0.38] });
    pdf.text(colX[2] + 6, pdf.y, row[2].slice(0, 22), { font: 'F3', size: 9, color: [0.04, 0.07, 0.13] });
    pdf.text(colX[3] + 6, pdf.y, row[3], { font: 'F3', size: 9, color: [0.06, 0.62, 0.54] });
    pdf.y -= 6;
    pdf.line(M, pdf.y, M + W, pdf.y, [0.93, 0.95, 0.97], 0.5);
    pdf.y -= 13;
  }

  // Column Changes
  pdf.sectionTitle('Column Changes');
  if (addedCols.length === 0 && removedCols.length === 0) {
    pdf.text(M, pdf.y, 'No column additions or removals detected between these versions.', { font: 'F1', size: 9.5, color: [0.42, 0.49, 0.58] });
    pdf.y -= 18;
  } else {
    for (const c of addedCols) {
      pdf.ensureSpace(18);
      pdf.text(M + 6, pdf.y, `+ Added column: ${c}`, { font: 'F3', size: 9.5, color: [0.02, 0.59, 0.41] });
      pdf.y -= 15;
    }
    for (const c of removedCols) {
      pdf.ensureSpace(18);
      pdf.text(M + 6, pdf.y, `- Removed column: ${c}`, { font: 'F3', size: 9.5, color: [0.86, 0.15, 0.15] });
      pdf.y -= 15;
    }
  }

  // Data Type Changes
  pdf.sectionTitle('Data Type Changes');
  if (!typeChanges || typeChanges.length === 0) {
    pdf.text(M, pdf.y, 'No data type changes detected between these versions.', { font: 'F1', size: 9.5, color: [0.42, 0.49, 0.58] });
    pdf.y -= 18;
  } else {
    for (const tc of typeChanges) {
      pdf.ensureSpace(18);
      pdf.text(M + 6, pdf.y, `${tc.column}: ${tc.base_type} -> ${tc.head_type}`, { font: 'F3', size: 9.5, color: [0.22, 0.28, 0.36] });
      pdf.y -= 15;
    }
  }

  // PCA Drift Analysis
  const mseSuffix = reconstructionMse != null ? ` | MSE: ${Number(reconstructionMse).toFixed(4)}` : '';
  pdf.sectionTitle(`PCA Drift Analysis (${maxShift > 0.3 ? 'Drift Detected' : 'Stable'}${mseSuffix})`);
  if (!pcaDriftList || pcaDriftList.length === 0) {
    pdf.text(M, pdf.y, 'No PCA drift metrics available for these versions.', { font: 'F1', size: 9.5, color: [0.42, 0.49, 0.58] });
    pdf.y -= 18;
  } else {
    for (const pc of pcaDriftList) {
      pdf.ensureSpace(22);
      const shift = Number(pc.shift) || 0;
      const barColor = shift > 0.3 ? [0.94, 0.27, 0.27] : shift > 0.15 ? [0.96, 0.62, 0.04] : [0.06, 0.73, 0.51];
      pdf.text(M + 4, pdf.y, pc.component || 'PC', { font: 'F2', size: 9.5 });
      pdf.rect(M + 60, pdf.y - 2, 260, 8, [0.93, 0.95, 0.97]);
      const fillW = Math.min(260, Math.max(4, (shift / 0.5) * 260));
      pdf.rect(M + 60, pdf.y - 2, fillW, 8, barColor);
      const varTxt = pc.explainedVar != null ? ` (${Math.round(pc.explainedVar * 100)}% var)` : '';
      pdf.text(M + 335, pdf.y, `Delta ${shift.toFixed(2)}${varTxt}`, { font: 'F3', size: 9, color: barColor });
      pdf.y -= 18;
    }
  }

  // Version Notes
  pdf.sectionTitle('Version Notes');
  for (const [label, ver] of [['Base Version', baseVersion], ['Compare Version (HEAD)', compareVersion]]) {
    pdf.ensureSpace(40);
    pdf.text(M, pdf.y, `${label}: ${ver.label || ver.version || '-'} (${ver.date || '-'} | ${ver.author || 'You'})`, { font: 'F2', size: 9.5 });
    pdf.y -= 13;
    const noteLines = wrapText(ver.note || 'No version notes recorded.', 92);
    for (const ln of noteLines) {
      pdf.ensureSpace(14);
      pdf.text(M + 10, pdf.y, ln, { font: 'F1', size: 9, color: [0.35, 0.42, 0.50] });
      pdf.y -= 12;
    }
    pdf.y -= 4;
  }

  const bytes = pdf.buildBytes();
  const blob = new Blob([bytes], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeName = (datasetName || 'dataset').replace(/[^a-z0-9_-]+/gi, '_');
  const bTag = (baseVersion.version || 'base').replace(/[^a-z0-9_-]+/gi, '_');
  const cTag = (compareVersion.version || 'compare').replace(/[^a-z0-9_-]+/gi, '_');
  a.href = url;
  a.download = `${safeName}_${bTag}_vs_${cTag}_report.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function downloadDatasetReportPdf(ds) {
  const pdf = new PdfBuilder();
  const M = pdf.margin;
  const W = pdf.pageW - M * 2;

  // Header banner
  pdf.rect(M, pdf.y - 54, W, 62, [0.05, 0.10, 0.18]);
  pdf.rect(M, pdf.y - 54, 5, 62, [0.06, 0.62, 0.54]);
  pdf.text(M + 16, pdf.y - 16, 'ResearchOS - Dataset Quality & Version Report', { font: 'F2', size: 15, color: [1, 1, 1] });
  pdf.text(M + 16, pdf.y - 34, `Dataset: ${ds.name || 'Dataset'}   |   Active Version: ${ds.currentVersion || 'V1'}   |   Type: ${ds.type || 'Tabular'}`, { font: 'F1', size: 10, color: [0.80, 0.92, 0.92] });
  pdf.text(M + 16, pdf.y - 47, `Generated: ${new Date().toLocaleString()}`, { font: 'F1', size: 8.5, color: [0.60, 0.72, 0.80] });
  pdf.y -= 74;

  // Summary cards row
  pdf.sectionTitle('Dataset Overview');
  const cards = [
    { label: 'Quality Score', val: `${ds.qualityScore ?? 100} / 100` },
    { label: 'Total Rows', val: String(ds.rows ?? 0) },
    { label: 'Columns', val: String(ds.columns ?? 0) },
    { label: 'File Size', val: String(ds.size || '0 B') },
  ];
  const cardW = (W - 18) / 4;
  cards.forEach((c, idx) => {
    const cx = M + idx * (cardW + 6);
    pdf.rect(cx, pdf.y - 42, cardW, 44, [0.97, 0.98, 0.99], [0.88, 0.91, 0.94]);
    pdf.text(cx + 8, pdf.y - 14, c.label.toUpperCase(), { font: 'F2', size: 7.5, color: [0.42, 0.49, 0.58] });
    pdf.text(cx + 8, pdf.y - 31, c.val, { font: 'F3', size: 11, color: [0.04, 0.07, 0.13] });
  });
  pdf.y -= 58;

  // Quality Dimensions
  pdf.sectionTitle('Quality Dimensions');
  const qualityList = ds.quality || [];
  if (qualityList.length === 0) {
    pdf.text(M, pdf.y, 'No quality breakdown available.', { font: 'F1', size: 9.5, color: [0.42, 0.49, 0.58] });
    pdf.y -= 18;
  } else {
    for (const q of qualityList) {
      pdf.ensureSpace(26);
      const label = q.label || q.metric || 'Dimension';
      const score = Number(q.score ?? 100);
      const barColor = score >= 90 ? [0.06, 0.73, 0.51] : score >= 75 ? [0.96, 0.62, 0.04] : [0.94, 0.27, 0.27];
      pdf.text(M + 4, pdf.y, `${label}: ${score}/100`, { font: 'F2', size: 9.5 });
      pdf.rect(M + 170, pdf.y - 2, 220, 8, [0.93, 0.95, 0.97]);
      pdf.rect(M + 170, pdf.y - 2, Math.max(4, (score / 100) * 220), 8, barColor);
      pdf.text(M + 402, pdf.y, q.status || '', { font: 'F3', size: 8.5, color: barColor });
      pdf.y -= 13;
      if (q.detail) {
        pdf.text(M + 10, pdf.y, q.detail, { font: 'F1', size: 8.5, color: [0.42, 0.49, 0.58] });
        pdf.y -= 13;
      }
    }
  }

  // Versions
  pdf.sectionTitle(`Version History (${(ds.versions || []).length})`);
  for (const v of (ds.versions || [])) {
    pdf.ensureSpace(24);
    pdf.text(
      M + 4,
      pdf.y,
      `${v.version} [${v.status || 'active'}] | ${v.rows ?? 0} rows x ${v.columns ?? 0} cols | ${v.size || '-'} | Quality ${v.qualityScore ?? 100} | ${v.date || ''}`,
      { font: 'F3', size: 8.5 },
    );
    pdf.y -= 14;
  }

  // Schema
  pdf.sectionTitle(`Column Schema (${(ds.columnSchema || []).length} columns)`);
  for (const col of (ds.columnSchema || []).slice(0, 40)) {
    pdf.ensureSpace(16);
    const miss = col.null_pct ?? col.missing ?? 0;
    const uniq = col.unique_count ?? col.unique ?? '-';
    pdf.text(
      M + 4,
      pdf.y,
      `${col.name || 'col'} (${col.type || 'Unknown'}) | Missing: ${miss}% | Unique: ${uniq}`,
      { font: 'F3', size: 8.5 },
    );
    pdf.y -= 13;
  }

  const bytes = pdf.buildBytes();
  const blob = new Blob([bytes], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeName = (ds.name || 'dataset').replace(/[^a-z0-9_-]+/gi, '_');
  a.href = url;
  a.download = `${safeName}_${ds.currentVersion || 'V1'}_report.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

