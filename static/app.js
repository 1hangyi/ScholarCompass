'use strict';

const $ = id => document.getElementById(id);
const svgPaths = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  arrowRight: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
  chevronDown: '<path d="m7 10 5 5 5-5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
  sliders: '<path d="M4 7h6m4 0h6M4 17h10m4 0h2"/><circle cx="12" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  minus: '<path d="M5 12h14"/>',
  book: '<path d="M12 6c-3-2-6-2-9-1v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1Zm0 0v14"/>',
  library: '<path d="M4 4h4v16H4zM10 4h4v16h-4zM16 5l4-1 3 15-4 1z"/>',
  activity: '<path d="M4 5h16M4 12h10M4 19h13"/><circle cx="19" cy="12" r="2"/>',
  external: '<path d="M14 4h6v6m-9 3 9-9M10 5H4v15h15v-6"/>'
};
const sourceNames = {arxiv: 'arXiv', openalex: 'OpenAlex', crossref: 'Crossref'};
const kindNames = {problem: '研究问题', method: '方法', finding: '发现'};
const statusNames = {
  running: ['正在整理', 'running'], completed_needs_review: ['已完成', ''],
  completed_with_gaps: ['部分结果待完善', 'warning'], no_results: ['暂无结果', 'warning'],
  failed: ['未能完成', 'failed']
};
const reviewNames = {
  supported: '模型判断：这段原文支持该总结，仍建议人工确认。',
  unclear: '这段原文与总结的对应关系尚不清楚，建议核对全文。',
  unsupported: '当前片段不足以支持该总结，建议核对全文。'
};
const app = {runId: '', data: {}, config: {}, view: 'papers', pageSize: 20, timer: null,
  toastTimer: null, editing: false, decisions: new Map(), drawerPaper: null};
try { app.runId = localStorage.getItem('scholar_compass_run') || ''; } catch (_) { /* private browsing */ }

function el(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined && text !== null) item.textContent = String(text);
  if (className) item.className = className;
  return item;
}
function icon(name) {
  const item = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [key, value] of Object.entries({viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
    'stroke-width': '1.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true'})) item.setAttribute(key, value);
  item.innerHTML = svgPaths[name] || svgPaths.book; // Trusted, static SVG paths only.
  return item;
}
function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach(item => item.replaceChildren(icon(item.dataset.icon)));
}
function makeButton(text, className, name, action) {
  const button = el('button', undefined, className);
  button.type = 'button';
  if (name) button.append(icon(name));
  button.append(document.createTextNode(text));
  if (action) button.addEventListener('click', action);
  return button;
}
function list(value) { return Array.isArray(value) ? value : []; }
function modelConfigured() { return app.config.model_configured ?? app.config.mode === 'local_llm'; }
function historicalRun() { return !!app.data.imported_history || app.data.state?.data_mode === 'frozen_selection_evidence_refresh'; }
function modelRun() { return app.data.state?.mode === 'local_llm'; }
function renderRuntime() {
  const configured = modelConfigured();
  $('runtimeStatus').classList.toggle('retrieval-mode', !configured);
  $('runtimeTitle').textContent = configured ? '模型调研后端已配置 · 可提交新任务' : '当前仅支持检索与摘要摘录 · 模型未连接';
  $('runtimeDescription').textContent = configured ? '新任务会执行问题规划、论文筛选、摘要阅读、支持关系审计与综合；执行过程显示在结果页。' :
    '新任务会检索论文、合并重复记录并摘录摘要；问题拆分、模型阅读、语义审计和跨论文综合暂不可用。历史模型结果仍可查看。';
  const option = $('ranking').querySelector('option[value="qwen"]');
  option.disabled = !configured;
  option.title = configured ? '' : '连接模型后可使用语义重排';
  if (!configured && $('ranking').value === 'qwen') $('ranking').value = 'lexical';
  $('rankingHelp').hidden = configured;
  $('question').placeholder = configured ? '例如：大模型代码生成中，搜索、验证器和迭代修复分别怎样利用推理时计算？' :
    '无模型时建议输入英文关键词，例如：code generation search verifier';
  const keywordExamples = ['code generation search verifier', 'long context language model position bias', 'vision language multimodal retrieval'];
  document.querySelectorAll('[data-example]').forEach((button, index) => {
    button.dataset.modelExample ??= button.dataset.example;
    button.dataset.example = configured ? button.dataset.modelExample : keywordExamples[index] || button.dataset.modelExample;
  });
}
function safeUrl(value) {
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) ? url.href : null; }
  catch (_) { return null; }
}
function link(text, url, className) {
  const href = safeUrl(url);
  if (!href) return el('span', text, className);
  const item = el('a', text, className);
  item.href = href; item.target = '_blank'; item.rel = 'noopener noreferrer';
  return item;
}
function persistRun() { try { localStorage.setItem('scholar_compass_run', app.runId); } catch (_) {} }
function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(app.toastTimer); app.toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4000);
}
function showError(text) { $('error').textContent = text; $('error').hidden = !text; }
function friendlyError(error) {
  const text = String(error?.message || error);
  if (/unknown task/i.test(text)) return '这份历史记录暂时无法读取，请选择另一份调研记录。';
  if (/another job|already running/i.test(text)) return '还有一份调研正在进行，请等它完成后再开始。';
  if (/budget|year range|research question|source selection/i.test(text)) return '请检查研究问题、年份和已选择的论文来源。';
  if (/loopback/i.test(text)) return '请使用 http://127.0.0.1:8877 访问此页面。';
  return '暂时无法连接调研服务。请确认服务器连接正常，再刷新重试。';
}
async function api(url, data) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(url, data === undefined ? {signal: controller.signal} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data), signal: controller.signal
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    return result;
  } finally { clearTimeout(timeout); }
}
function dateLabel(timestamp) {
  if (!timestamp) return '';
  return new Date(timestamp * 1000).toLocaleDateString('zh-CN', {month: 'long', day: 'numeric'});
}
function showNav(visible) {
  document.body.classList.toggle('nav-open', visible);
  $('navScrim').hidden = !visible;
}
function renderHistory() {
  const recent = list(app.config.recent_runs);
  $('historyCount').textContent = recent.length || '';
  $('historyList').replaceChildren();
  if (!recent.length) $('historyList').append(el('p', '还没有调研记录', 'sidebar-empty'));
  for (const item of recent) {
    const button = el('button', undefined, 'history-item' + (item.id === app.runId ? ' selected' : ''));
    button.type = 'button'; button.title = item.question;
    button.append(el('span', item.question || '未命名调研', 'history-title'));
    const status = item.historical ? '历史样例' : statusNames[item.status]?.[0] || '整理中';
    button.append(el('span', `${dateLabel(item.saved_at)} · ${status}`, 'history-date'));
    button.addEventListener('click', () => { showNav(false); loadRun(item.id); });
    $('historyList').append(button);
  }
}
function openComposer() {
  if (!app.editing) $('question').value = '';
  app.editing = true; $('composer').hidden = false;
  $('results').hidden = true; $('exportMenu').hidden = true;
  $('closeComposer').hidden = !app.runId;
  $('initialEmpty').hidden = true; showNav(false);
  window.scrollTo({top: 0, behavior: 'smooth'}); $('question').focus();
}
function editCurrentResearch() {
  const state = app.data.state || {}, budgets = state.budgets || {};
  openComposer();
  $('question').value = state.question || '';
  if (state.year_from) $('yearFrom').value = state.year_from;
  if (state.year_to) $('yearTo').value = state.year_to;
  for (const [id, value] of [['topK', budgets.top_k], ['rounds', budgets.rounds]]) {
    if ([...$(id).options].some(option => option.value === String(value))) $(id).value = value;
  }
  if (list(budgets.sources).length) document.querySelectorAll('input[name=source]').forEach(input => { input.checked = budgets.sources.includes(input.value); });
  const requested = budgets.request_budget_requested;
  $('requestBudget').value = [...$('requestBudget').options].some(option => option.value === String(requested)) ? String(requested) : '';
  const mode = state.data_mode;
  $('mode').value = mode === 'replay' ? 'replay' : 'live';
  $('ranking').value = modelConfigured() && budgets.ranking_mode === 'qwen' ? 'qwen' : 'lexical';
  settingsDescription();
}
function settingsDescription() {
  $('settingsDescription').textContent = `${$('yearFrom').value}—${$('yearTo').value} · 精选${$('topK').value}篇`;
}
function setView(view) {
  app.view = view; app.pageSize = 20;
  document.querySelectorAll('[data-view]').forEach(button => button.setAttribute('aria-selected', String(button.dataset.view === view)));
  $('summary').hidden = view !== 'summary'; $('papers').hidden = view === 'summary';
  $('listHeading').hidden = view === 'summary'; $('resultSearch').hidden = view === 'summary';
  $('listDescription').textContent = view === 'all' ? '已去重的候选文献，可进一步筛选' : '与你的问题相关的重点论文';
  renderContent();
}
function cardMap() { return new Map(list(app.data.cards).map(card => [card.paper_id, card])); }
function paperMap() { return new Map([...list(app.data.papers), ...list(app.data.selected)].map(paper => [paper.id, paper])); }

async function markPaper(paper, decision) {
  const runId = app.runId;
  try {
    await api('/api/feedback', {run_id: runId, paper_id: paper.id, decision, note: ''});
    app.decisions.set(paper.id, decision);
    if (runId === app.runId) renderPapers();
    toast(decision === 'include' ? '已标记为相关。点击“使用反馈重新运行”，下次遇到相同论文时优先保留。' : '已标记为不相关。点击“使用反馈重新运行”，下次遇到相同论文时将排除。');
  } catch (error) { toast(friendlyError(error)); }
}
function paperCard(paper, card, index) {
  const article = el('article', undefined, 'paper-card');
  const top = el('div', undefined, 'paper-top');
  top.append(el('span', String(index + 1).padStart(2, '0'), 'paper-index'));
  const main = el('div', undefined, 'paper-main');
  const heading = el('h2', undefined, 'paper-title'); heading.append(link(paper.title, paper.url)); main.append(heading);
  const authors = list(paper.authors);
  const meta = [paper.year, authors.slice(0, 3).join(', ') + (authors.length > 3 ? ' 等' : ''), paper.venue].filter(Boolean).join(' · ');
  const authorLine = el('p', meta, 'paper-authors'); authorLine.title = authors.join(', '); main.append(authorLine);
  const tags = el('div', undefined, 'paper-tags');
  for (const source of list(paper.sources)) tags.append(el('span', sourceNames[source] || source, 'source-tag'));
  if (card && ['unverified', 'semantic_concern_needs_human_review'].includes(card.audit_status)) tags.append(el('span', '有待核对', 'review-tag'));
  if (!paper.abstract) tags.append(el('span', '暂无摘要', 'source-tag'));
  main.append(tags);
  const claims = list(card?.claims);
  if (claims.length) {
    const ul = el('ul', undefined, 'claim-list');
    for (const claim of claims) {
      const li = el('li');
      if (kindNames[claim.kind]) li.append(el('span', kindNames[claim.kind], 'claim-kind'));
      li.append(document.createTextNode(claim.statement || '')); ul.append(li);
    }
    main.append(ul);
  } else {
    main.append(el('p', paper.abstract || '当前来源未提供摘要，可前往原文页面继续阅读。', 'paper-abstract'));
  }
  const footer = el('div', undefined, 'paper-footer');
  footer.append(makeButton(claims.length ? '查看原文依据' : '查看论文详情', 'text-button', 'book', () => openEvidence(paper.id)));
  const actions = el('div', undefined, 'paper-actions');
  const decision = app.decisions.get(paper.id) || paper.feedback;
  if (decision) actions.append(el('span', decision === 'include' ? '已标为相关' : '已标为不相关', 'paper-feedback'));
  actions.append(makeButton('有帮助', 'feedback-button' + (decision === 'include' ? ' chosen' : ''), 'check', () => markPaper(paper, 'include')));
  actions.append(makeButton('不相关', 'feedback-button' + (decision === 'exclude' ? ' chosen' : ''), 'minus', () => markPaper(paper, 'exclude')));
  footer.append(actions); main.append(footer); top.append(main); article.append(top);
  return article;
}
function renderPapers() {
  if (app.view === 'summary') return;
  const cards = cardMap(), query = $('filter').value.trim().toLocaleLowerCase();
  let papers = [...list(app.view === 'all' ? app.data.papers : app.data.selected)];
  if (query) papers = papers.filter(p => `${p.title} ${list(p.authors).join(' ')}`.toLocaleLowerCase().includes(query));
  if ($('sort').value === 'newest') papers.sort((a, b) => (b.year || 0) - (a.year || 0));
  $('papers').replaceChildren(); $('loadMore').hidden = true;
  if (!papers.length) {
    if (app.data.active && !query) {
      for (let i = 0; i < 2; i++) {
        const skeleton = el('div', undefined, 'skeleton-card'); skeleton.setAttribute('aria-hidden', 'true');
        for (let j = 0; j < 4; j++) skeleton.append(el('div', undefined, 'skeleton-line'));
        $('papers').append(skeleton);
      }
    } else {
      const empty = el('div', undefined, 'no-results');
      empty.append(el('h3', query ? '没有符合筛选条件的论文' : '暂时没有可展示的论文'));
      empty.append(el('p', query ? '试试其他标题关键词或作者姓名。' : '你可以调整研究问题，或扩大年份范围后重新调研。'));
      if (query) empty.append(makeButton('清除筛选', 'text-button', null, () => { $('filter').value = ''; renderPapers(); }));
      $('papers').append(empty);
    }
    return;
  }
  papers.slice(0, app.pageSize).forEach((paper, index) => $('papers').append(paperCard(paper, cards.get(paper.id), index)));
  $('loadMore').hidden = papers.length <= app.pageSize;
}
function reportSections(markdown) {
  const parts = []; let current = null;
  for (const line of String(markdown || '').split('\n')) {
    if (line.startsWith('## ')) {
      const title = line.slice(3).trim();
      if (/^\d+\./.test(title) || title === '检索边界') break;
      current = {title, lines: []}; parts.push(current);
    } else if (current) current.lines.push(line);
  }
  return parts;
}
function renderSummary() {
  const target = $('summary'); target.replaceChildren();
  if (!app.data.report) {
    target.append(el('h2', app.data.active ? '正在整理研究脉络…' : '调研综述尚未生成'));
    target.append(el('p', app.data.active ? '论文阅读完成后，我们会汇总主要方法与发现。' : '目前可先浏览论文列表和对应摘要。', 'document-subtitle'));
    return;
  }
  target.append(el('h2', modelRun() ? '研究脉络与关键发现' : '摘要摘录与阅读清单'));
  target.append(el('p', modelRun() ? '依据本轮论文摘要整理 · 建议结合全文确认适用条件' : '本次未运行模型综合，可查看论文摘要及原文。', 'document-subtitle'));
  const papers = paperMap();
  for (const part of reportSections(app.data.report)) {
    if (part.title === '建议阅读顺序') continue;
    const section = el('section', undefined, part.title === '调研概述' ? 'summary-intro' : 'summary-section');
    if (part.title !== '调研概述') section.append(el('h3', part.title));
    const refs = [];
    const content = part.lines.filter(line => {
      if (line.startsWith('依据：')) { for (const key of papers.keys()) if (line.includes(key)) refs.push(key); return false; }
      return true;
    }).join('\n').trim();
    for (const paragraph of content.split(/\n\s*\n/)) if (paragraph.trim()) section.append(el('p', paragraph.trim()));
    if (refs.length) {
      const citations = el('div', undefined, 'citations'); citations.append(el('span', '参考论文'));
      for (const id of refs) {
        const b = makeButton(papers.get(id).title, 'citation', null, () => openEvidence(id)); b.title = papers.get(id).title; citations.append(b);
      }
      section.append(citations);
    }
    target.append(section);
  }
  if (list(app.data.selected).length) {
    const section = el('section', undefined, 'summary-section'); section.append(el('h3', '推荐阅读顺序'));
    section.append(el('p', '按本轮相关性排序，先从这些论文开始。', 'document-subtitle'));
    const ol = el('ol', undefined, 'reading-list');
    for (const p of app.data.selected) {
      const li = el('li'); li.append(makeButton(p.title, '', null, () => openEvidence(p.id)));
      if (p.inclusion_reason) li.append(el('small', p.inclusion_reason)); ol.append(li);
    }
    section.append(ol); target.append(section);
  }
}
function renderContent() {
  renderPapers();
  if (app.view === 'summary') renderSummary();
}
function openEvidence(id) {
  const paper = paperMap().get(id); if (!paper) return;
  const card = cardMap().get(id); app.drawerPaper = id;
  const target = $('evidenceContent'); target.replaceChildren();
  const title = el('h2', paper.title, 'paper-title'); title.id = 'evidenceTitle'; target.append(title);
  target.append(el('p', [paper.year, list(paper.authors).slice(0, 4).join(', ')].filter(Boolean).join(' · '), 'paper-authors'));
  const original = link('打开论文原文 ↗', paper.url, 'text-button'); target.append(original);
  target.append(el('p', '以下内容依据论文摘要整理。你可以对照原文，确认总结是否保留了必要的条件与限制。', 'drawer-intro'));
  const claims = list(card?.claims);
  if (claims.length) {
    claims.forEach((claim, i) => {
      const section = el('section', undefined, 'evidence-item'); section.append(el('h3', `${i + 1}. ${claim.statement || ''}`));
      const typeNames = {author_proposal: '作者提出', reported_result: '实验报告', hypothesis: '作者推测', background: '研究背景', unspecified: '待核对'};
      if (typeNames[claim.claim_type]) section.append(el('p', typeNames[claim.claim_type], 'claim-kind'));
      const parts = list(claim.quote_parts);
      const excerpts = parts.length ? parts : [{text: claim.quote, ...list(card.evidence).find(e => e.id === claim.evidence_id)}];
      for (const part of excerpts) {
        section.append(el('blockquote', part.text || '暂未定位到相应原文，请核对论文。'));
        const caption = el('div', undefined, 'evidence-caption'); caption.append(el('span', '论文摘要 · 原文片段'));
        if (part.page) caption.append(el('span', `第${part.page}页`));
        if (part.source_ending_unpunctuated) caption.append(el('span', '来源末尾未闭句，请核对原文'));
        section.append(caption);
      }
      const verdict = claim.semantic_review?.verdict;
      if (reviewNames[verdict]) section.append(el('p', reviewNames[verdict], 'evidence-verdict' + (verdict === 'supported' ? '' : ' concern')));
      target.append(section);
    });
  } else {
    target.append(el('h3', '原始摘要', 'drawer-subheading'));
    target.append(el('p', paper.abstract || '当前来源没有提供摘要，请打开论文原文继续阅读。', 'drawer-text'));
  }
  if (paper.inclusion_reason) { target.append(el('h3', '为什么推荐这篇论文', 'drawer-subheading')); target.append(el('p', paper.inclusion_reason, 'drawer-text')); }
  const limitations = list(card?.limitations).map(text => /^not available in abstract$/i.test(text.trim()) ? '摘要中未明确说明研究局限，建议结合全文核对。' : text);
  if (limitations.length) {
    target.append(el('h3', '阅读时留意', 'drawer-subheading'));
    limitations.forEach(text => target.append(el('p', text, 'drawer-text')));
  }
  if (!$('evidenceDialog').open) $('evidenceDialog').showModal();
}

const actionNames = {
  start: '整理研究问题', search_round: '查找相关论文', source_result: '获取文献记录',
  plan_completed: '形成研究子题与检索计划', screening_started: '开始判断候选论文的相关性', screening_completed: '完成本轮论文筛选',
  paper_reading_started: '开始整理一篇论文的摘要', synthesis_started: '开始综合已通过检查的证据', synthesis_completed: '完成综合主题',
  deduplicate_and_rank: '合并重复记录，筛选相关论文', coverage_checked: '检查研究方向的覆盖情况',
  stop_search: '完成本轮文献检索', card_repair: '重新定位原文依据', paper_card_completed: '完成一篇论文的内容整理',
  semantic_audit_started: '对照原文检查总结', semantic_audit_completed: '完成总结与原文的对应检查',
  semantic_reranked: '结合研究需求调整阅读顺序', frozen_evidence_refresh: '重新核对已选论文的原文依据',
  adaptive_allocation: '按资料缺口分配检索请求', feedback_policy: '检查历史反馈的学习效果',
  exported: '生成调研资料', failed: '调研中断'
};
function renderActivity() {
  const target = $('activityContent'); target.replaceChildren();
  target.append(el('p', '这里保留文献检索和内容整理的过程，便于了解来源与查找问题。', 'activity-intro'));
  const events = list(app.data.events);
  if (!events.length) target.append(el('p', '完成一次调研后，可以在这里查看整理过程。', 'drawer-text'));
  for (const event of events) {
    const row = el('div', undefined, 'activity-item');
    const seconds = Math.max(0, Math.round(Number(event.seconds) || 0));
    row.append(el('span', `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`, 'activity-time'));
    const copy = el('div', undefined, 'activity-copy'); copy.append(el('strong', actionNames[event.action] || '整理调研资料'));
    if (event.source) copy.append(el('p', `${sourceNames[event.source] || event.source} · ${event.status === 'ok' ? `找到${event.count || 0}条记录` : '暂时无法获取'}`));
    if (event.action === 'search_round' && event.reason === 'uncovered_topics') copy.append(el('p', '部分研究方向资料不足，正在扩大查询范围。'));
    if (event.action === 'deduplicate_and_rank') copy.append(el('p', `合并后${event.unique}篇候选文献。`));
    if (event.action === 'adaptive_allocation' && event.decision?.allocations?.length) {
      copy.append(el('p', `本轮安排${event.decision.allocations.length}次来源查询，剩余请求预算${event.decision.remaining_after}次。`));
    }
    if (event.action === 'feedback_policy') {
      const message = event.enabled ? '历史反馈通过保留集检查，将用于调整本题的候选顺序。' :
        event.status === 'validation_rejected' ? '历史反馈的验证效果不足，本次沿用原有排序。' : '本题的反馈样本还不足，本次沿用原有排序。';
      copy.append(el('p', message));
    }
    row.append(copy); target.append(row);
  }
  const debug = el('details'); debug.append(el('summary', '开发者详情'));
  debug.append(el('pre', JSON.stringify({model: app.config.model, state: app.data.state, coverage: app.data.coverage,
    source_requests: app.data.source_requests, possible_versions: app.data.possible_versions, semantic_audit: app.data.semantic_audit,
    coordinator_decisions: app.data.coordinator_decisions, feedback_policy: app.data.feedback_policy}, null, 2)));
  target.append(debug);
}
function openActivity() { renderActivity(); if (!$('activityDialog').open) $('activityDialog').showModal(); }
function progressText() {
  const events = list(app.data.events), last = events[events.length - 1];
  if (!last || last.role === 'planner') return ['正在整理你的研究问题', '明确方向后，会开始查找相关论文。'];
  if (last.role === 'reader') return ['正在阅读论文，提炼关键内容', `已整理${events.filter(e => e.action === 'paper_card_completed').length}篇论文。`];
  if (last.role === 'auditor') return ['正在对照原文检查总结', '确认主要发现能否在论文摘要中找到依据。'];
  if (last.role === 'synthesizer') return ['正在汇总研究脉络', '把不同论文的方法与发现整理成调研资料。'];
  if (last.action === 'card_repair') return ['正在核对原文依据', '部分内容需要重新定位对应片段。'];
  return ['正在查找并筛选相关论文', '会合并不同来源的重复记录，并保留相关结果。'];
}
function renderExecution() {
  const data = app.data, state = data.state || {}, events = list(data.events), calls = list(state.model_calls);
  const topics = list(data.plan?.topics), traces = list(data.source_requests), cards = list(data.cards);
  const claims = cards.flatMap(card => list(card.claims));
  const checks = list(data.semantic_audit?.checks).length ? list(data.semantic_audit.checks) : claims.map(claim => claim.semantic_review).filter(Boolean);
  const themes = list(data.synthesis?.themes), counts = state.counts || {};
  const hasCall = role => calls.some(call => call.role === role);
  const hasEvent = action => events.some(event => event.action === action);
  const active = !!data.active, model = modelRun(), historical = historicalRun();
  const unavailable = new Set(['metadata_only', 'evidence_unavailable']);
  const readCount = Math.max(cards.filter(card => !unavailable.has(card.audit_status)).length,
    events.filter(event => event.action === 'paper_card_completed' && !unavailable.has(event.audit_status)).length);
  const successful = traces.filter(trace => trace.status === 'ok').length;
  const failed = traces.filter(trace => trace.status === 'error').length;
  const concerns = checks.filter(check => check.verdict !== 'supported').length;
  const last = events[events.length - 1];
  $('executionSummary').textContent = historical ? '历史调研记录 · 查看归档产出，本页没有重新执行这些步骤。' :
    active ? '本次任务正在执行。下面的状态与数字来自已保存的执行记录。' :
    model ? '本次模型任务的实际产出；支持关系仍需要人工核对。' : '本次执行了检索、排序和摘要摘录；模型阅读、语义审计与综合未启用。';
  $('executionPanel').classList.toggle('historical-execution', historical);
  const stage = (produced, started, skipped = false) => skipped ? ['skipped', '未启用'] :
    produced ? ['done', historical ? '归档产出' : '已产出'] : active && started ? ['active', '执行中'] : ['pending', active ? '待执行' : '无产出'];
  const steps = [
    {name: model ? '规划 · Planner' : '查询准备', ...{status: stage(topics.length > 0, last?.role === 'planner')},
      detail: topics.length ? `${topics.length}个子题${historical && !hasCall('planner') ? ' · 沿用冻结计划' : model ? '' : ' · 原问题直接检索'}` : '等待检索计划'},
    {name: '检索 · Searcher', status: stage(traces.length > 0, last?.role === 'searcher' || hasEvent('search_round')),
      detail: traces.length ? `${traces.length}次请求 · ${successful}成功 / ${failed}失败` : '等待来源返回记录'},
    {name: model ? '筛选 · Screener' : '去重与关键词排序', status: stage(counts.unique !== undefined || data.selected !== undefined || hasEvent('screening_completed'), hasEvent('screening_started') || hasEvent('deduplicate_and_rank')),
      detail: counts.unique !== undefined ? `${counts.unique}篇候选 · 精选${counts.selected ?? list(data.selected).length}篇` : '等待候选论文'},
    {name: model ? '阅读 · Reader' : '摘要摘录', status: stage(readCount > 0, last?.role === 'reader'),
      detail: readCount ? `${readCount}篇${model ? '证据卡' : '摘要记录'}${claims.length ? ` · ${claims.length}条${model ? '论断' : '摘录'}` : ''}` : '等待可阅读摘要'},
    {name: '语义审计 · Auditor', status: stage(checks.length > 0 || hasEvent('semantic_audit_completed'), hasEvent('semantic_audit_started'), !model),
      detail: !model ? '未运行模型支持关系判断' : checks.length ? `${checks.length}条支持检查 · ${concerns}条存疑` : '等待可审计证据'},
    {name: '综合 · Synthesizer', status: stage(hasCall('synthesizer') || themes.length > 0 || hasEvent('synthesis_completed'), hasEvent('synthesis_started'), !model),
      detail: !model ? '未生成跨论文模型综述' : themes.length ? `${themes.length}个综合主题 · 可查看调研综述` : hasCall('synthesizer') ? '已生成综合结果 · 可查看调研综述' : '等待通过审计的卡片'}
  ];
  $('executionSteps').replaceChildren();
  for (const [index, step] of steps.entries()) {
    const [css, label] = step.status;
    const item = el('li', undefined, 'execution-step ' + css);
    item.dataset.stage = ['planner', 'searcher', 'screener', 'reader', 'auditor', 'synthesizer'][index];
    item.dataset.status = css;
    const heading = el('div', undefined, 'execution-step-heading');
    heading.append(el('strong', step.name), el('span', label, 'execution-step-status'));
    item.append(heading, el('p', step.detail)); $('executionSteps').append(item);
  }
  const evidence = $('executionEvidence'); evidence.replaceChildren();
  if (topics.length) {
    const section = el('div'); section.append(el('h3', model ? '拆分出的研究子题' : '本次检索问题'));
    const values = el('ul', undefined, 'execution-topics');
    for (const topic of topics) values.append(el('li', topic.name || topic.query));
    section.append(values); evidence.append(section);
  }
  if (traces.length) {
    const section = el('div'); section.append(el('h3', '来源实际返回'));
    const sources = [...new Set(traces.map(trace => trace.source))];
    const values = el('div', undefined, 'execution-source-list');
    for (const source of sources) {
      const requests = traces.filter(trace => trace.source === source);
      const ok = requests.filter(trace => trace.status === 'ok').length;
      const errors = requests.filter(trace => trace.status === 'error').length;
      const records = requests.reduce((total, trace) => total + (Number(trace.count) || 0), 0);
      values.append(el('span', `${sourceNames[source] || source}：${records}条记录 · ${ok}成功${errors ? ` / ${errors}失败` : ''}`, errors ? 'source-observation concern' : 'source-observation'));
    }
    section.append(values); evidence.append(section);
  }
  const decisions = list(data.coordinator_decisions?.decisions);
  if (decisions.length) {
    const latest = decisions[decisions.length - 1];
    const reasons = {all_topics_have_lexical_matches_not_exhaustive: '各子题已有关键词匹配结果', request_budget_exhausted: '来源请求预算用尽',
      round_budget_exhausted: '达到检索轮数上限', no_available_source: '暂无可用来源', no_new_query_or_available_source: '没有新的可执行查询'};
    const allocations = decisions.reduce((total, decision) => total + list(decision.allocations).length, 0);
    evidence.append(el('p', `自适应调度：已分配${allocations}次请求，剩余${latest.remaining_after ?? 0}次。${reasons[latest.stop_reason] ? '停止原因：' + reasons[latest.stop_reason] + '。' : ''}`, 'execution-note'));
  }
  const policy = data.feedback_policy;
  if (policy) {
    const labels = policy.class_counts || {}, positive = Number(labels.include) || 0, negative = Number(labels.exclude) || 0;
    const outcome = policy.enabled ? '保留集检查通过，已融合学习排序' : policy.status === 'validation_rejected' ? '保留集效果未达门槛，沿用原排序' : '样本不足，尚未启用学习排序';
    evidence.append(el('p', `反馈学习：本题可用标签相关${positive}篇、不相关${negative}篇；${outcome}。`, 'execution-note'));
  }
  $('feedbackGuide').textContent = '逐篇核对并标记相关性，再用同一问题重新运行。明确标签对相同论文生效；轻量学习需同题每类至少6篇标签并通过验证。调整问题会启动独立任务，当前不支持连续聊天追问。';
  for (const id of ['refineResearch', 'repeatResearch']) $(id).disabled = active || !state.question;
}
function renderResults() {
  const data = app.data, state = data.state || {}, selected = list(data.selected), papers = list(data.papers);
  $('results').hidden = app.editing; $('initialEmpty').hidden = true;
  $('resultTitle').textContent = data.active ? '正在整理你的调研' : historicalRun() ? '历史调研结果' : '调研结果';
  $('resultEyebrow').textContent = data.active ? '寻找值得阅读的论文' : historicalRun() ? '历史样例 · 非本次实时执行' : '你的研究资料';
  $('resultQuestion').textContent = state.question || '正在准备文献检索…';
  const [name, css] = statusNames[state.status] || ['准备中', 'running'];
  $('status').textContent = name; $('status').className = 'status-pill ' + css;
  $('resultMeta').replaceChildren();
  const meta = [];
  if (state.year_from && state.year_to) meta.push(`${state.year_from}—${state.year_to}`);
  if (state.counts?.unique !== undefined) meta.push(`汇总${state.counts.unique}篇文献`);
  if (state.counts?.selected !== undefined) meta.push(`精选${state.counts.selected}篇`);
  meta.push('根据摘要整理');
  meta.forEach(text => $('resultMeta').append(el('span', text)));
  $('paperCount').textContent = selected.length || ''; $('candidateCount').textContent = papers.length || '';
  $('progress').hidden = !data.active;
  if (data.active) { const [title, text] = progressText(); $('progressTitle').textContent = title; $('progressDescription').textContent = text; }
  $('start').disabled = !!data.active;
  const notices = [];
  if (list(state.failed_sources).length) notices.push('部分论文来源暂时无法获取，已保留其他来源的结果。');
  if (list(state.uncovered_topics).length) notices.push('有些研究方向的资料仍不充分，可以扩大范围后继续调研。');
  if (state.status === 'failed') notices.push('这次调研没有完成。你可以调整问题后重试，或查看调研过程。');
  $('resultNotice').textContent = notices.join(' '); $('resultNotice').hidden = !notices.length;
  $('exportMenu').hidden = app.editing || data.active || !data.report;
  $('exportZip').href = '/api/download?id=' + encodeURIComponent(app.runId);
  renderExecution();
  renderContent();
  if ($('activityDialog').open) renderActivity();
}
async function poll() {
  if (!app.runId) return;
  const id = app.runId;
  try {
    const data = await api('/api/status?id=' + encodeURIComponent(id));
    if (id !== app.runId) return;
    app.data = data; showError(''); renderResults();
    if (data.active) app.timer = setTimeout(poll, 2500);
    else {
      const record = list(app.config.recent_runs).find(item => item.id === id);
      if (record && data.state) record.status = data.state.status;
      renderHistory();
    }
  } catch (error) { if (id === app.runId) { showError(friendlyError(error)); $('start').disabled = false; } }
}
function loadRun(id) {
  clearTimeout(app.timer); app.runId = id; persistRun(); app.editing = false;
  $('composer').hidden = true; app.data = {}; app.pageSize = 20; $('filter').value = ''; showError('');
  renderHistory(); poll();
}
async function startResearch() {
  const question = $('question').value.trim();
  if (!question) { $('question').focus(); toast('先写下你想了解的研究问题。'); return; }
  const sources = [...document.querySelectorAll('input[name=source]:checked')].map(item => item.value);
  if (!sources.length) { $('searchSettings').open = true; toast('请至少选择一个论文来源。'); return; }
  $('start').disabled = true; showError('');
  try {
    const result = await api('/api/run', {question, year_from: Number($('yearFrom').value), year_to: Number($('yearTo').value),
      top_k: Number($('topK').value), rounds: Number($('rounds').value), sources, mode: $('mode').value, ranking: $('ranking').value,
      request_budget: $('requestBudget').value ? Number($('requestBudget').value) : null});
    app.config.recent_runs = [{id: result.id, question, status: 'running', saved_at: Date.now() / 1000}, ...list(app.config.recent_runs)].slice(0, 8);
    setView('papers'); loadRun(result.id);
  } catch (error) { showError(friendlyError(error)); $('start').disabled = false; }
}
function downloadBlob(filename, content, type) {
  const url = URL.createObjectURL(new Blob([content], {type}));
  const anchor = el('a'); anchor.href = url; anchor.download = filename; document.body.append(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000); $('exportMenu').open = false;
}
function exportPapers() {
  const escape = value => {
    let text = String(value ?? ''); if (/^[=+\-@]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  };
  const rows = [['论文标题', '作者', '年份', '来源', '原文链接'], ...list(app.data.selected).map(p => [p.title, list(p.authors).join('; '), p.year, list(p.sources).map(s => sourceNames[s] || s).join('; '), p.url])];
  downloadBlob('精选论文.csv', '\ufeff' + rows.map(row => row.map(escape).join(',')).join('\r\n'), 'text/csv;charset=utf-8');
}

$('newResearch').addEventListener('click', openComposer); $('topNew').addEventListener('click', openComposer);
$('closeComposer').addEventListener('click', () => { app.editing = false; $('composer').hidden = true; if (app.data.state) renderResults(); });
$('start').addEventListener('click', startResearch);
$('question').addEventListener('keydown', event => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); if (!$('start').disabled) startResearch(); } });
document.querySelectorAll('[data-example]').forEach(button => button.addEventListener('click', () => { $('question').value = button.dataset.example; $('question').focus(); }));
for (const id of ['yearFrom', 'yearTo', 'topK']) $(id).addEventListener('input', settingsDescription);
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => setView(button.dataset.view)));
$('filter').addEventListener('input', () => { app.pageSize = 20; renderPapers(); }); $('sort').addEventListener('change', renderPapers);
$('loadMore').addEventListener('click', () => { app.pageSize += 20; renderPapers(); });
$('activityButton').addEventListener('click', openActivity); $('progressDetails').addEventListener('click', openActivity);
$('executionDetails').addEventListener('click', openActivity);
$('refineResearch').addEventListener('click', editCurrentResearch);
$('repeatResearch').addEventListener('click', () => { editCurrentResearch(); startResearch(); });
$('navToggle').addEventListener('click', () => showNav(true)); $('navScrim').addEventListener('click', () => showNav(false));
$('exportReport').addEventListener('click', () => downloadBlob('调研报告.md', app.data.report || '', 'text/markdown;charset=utf-8'));
$('exportPapers').addEventListener('click', exportPapers);
document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(dialog => dialog.addEventListener('click', event => {
  const box = dialog.getBoundingClientRect();
  if (event.target === dialog && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom)) dialog.close();
}));
hydrateIcons();

async function initialize() {
  try {
    app.config = await api('/api/config');
    renderRuntime();
    $('yearTo').value = app.config.year; $('yearFrom').value = Math.max(1900, app.config.year - 4);
    for (const source of list(app.config.sources)) {
      const label = el('label'), input = el('input'); input.type = 'checkbox'; input.name = 'source'; input.value = source; input.checked = true;
      label.append(input, document.createTextNode(sourceNames[source] || source)); $('sources').append(label);
    }
    settingsDescription(); renderHistory();
    const recent = list(app.config.recent_runs);
    const remembered = recent.some(item => item.id === app.runId) ? app.runId : '';
    const id = app.config.active_run || remembered || recent[0]?.id;
    if (new URLSearchParams(window.location.search).get('new') === '1') { app.runId = ''; persistRun(); openComposer(); }
    else if (id) loadRun(id);
    else openComposer();
  } catch (error) {
    $('runtimeTitle').textContent = '调研服务未连接';
    $('runtimeDescription').textContent = '启动网页服务后刷新页面，再提交新的研究问题。';
    showError(friendlyError(error)); openComposer();
  }
}
initialize();
