'use strict';
// Classic script, loaded after app.js. No network calls and no mutation of map state.
(() => {
  const market = ['市场挂牌', '市场成交'];
  const money = n => n.toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const pct = n => n.toFixed(1) + '%';
  const options = (pairs, value) => pairs.map(([key, name]) =>
    '<option value="' + esc(key) + '"' + (key === value ? ' selected' : '') + '>' + esc(name) + '</option>').join('');
  const field = (name, label, content, wide = false) =>
    '<label class="dc-field' + (wide ? ' dc-wide' : '') + '" for="dc-' + name + '"><span>' + label + '</span>' + content + '</label>';
  const select = (name, label, pairs, value) => field(name, label, '<select id="dc-' + name + '">' + options(pairs, value) + '</select>');
  function numeric(name, label, {value = '', min = 0, max = 10000000, step = '0.01', required = false} = {}) {
    return field(name, label, '<input type="number" id="dc-' + name + '" min="' + min + '" max="' + max +
      '" step="' + step + '" value="' + esc(value) + '" placeholder="' + (required ? '请输入' : '0') +
      '" inputmode="' + (step === 1 ? 'numeric' : 'decimal') + '"' + (required ? ' required' : '') + '>');
  }
  const dc = name => document.getElementById('dc-' + name);
  function picked(name) {
    const input = dc(name);
    return input.validity.valid ? (input.value === '' ? 0 : input.valueAsNumber) : NaN;
  }

  // Only single residential units, never project averages. The same cross-posted
  // offer contributes once even when it is visible on more than one platform.
  function distribution(records, value) {
    const unique = [], seen = new Set(), bySource = new Map();
    for (const r of records) {
      bySource.set(r.source, (bySource.get(r.source) || 0) + 1);
      if (r.jointQuote && seen.has(r.jointQuote)) continue;
      if (r.jointQuote) seen.add(r.jointQuote);
      unique.push(r);
    }
    const n = unique.length;
    if (!n) return {n: 0};
    const summary = RentStats.summarize(records, 'all', weighting);
    const {entries} = RentStats.pooled(records, weighting);
    const price4 = +value.toFixed(4);
    const rank = entries.reduce((sum, {r,mass}) =>
      sum + mass * (r.price < price4 ? 1 : r.price === price4 ? 0.5 : 0), 0);
    return {n, bySource, q1: summary.p25, median: summary.median, q3: summary.p75,
      percentile: 100 * rank / n, estimates: unique.filter(estimated).length,
      points: new Set(unique.map(pointKey)).size, stations: unique.filter(r => r.precision === '站点').length};
  }

  function assessmentLocations(data) {
    const items = [];
    for (const s of mapView.stations) items.push({name: s.name + '站', site: s, context: '轨道站'});
    const keys = new Set();
    for (const r of data) {
      const key = JSON.stringify([r.name, pointKey(r)]);
      if (keys.has(key)) continue;
      keys.add(key);
      const label = r.station ? r.station + '站附近' : r.precision;
      items.push({name: r.name, site: r, estate: true, context: r.district + ' · ' + label});
    }
    return items;
  }

  function assess() {
    const data = window.decisionRows().filter(r => market.includes(r.kind) && ['整租', '合租'].includes(r.leaseMode)
      && r.count === 1 && Number.isFinite(r.price) && r.price > 0 && r.area > 0);
    const sites = assessmentLocations(data);
    const mapCenter = mapView.point(mapView.w / 2, mapView.h / 2);
    const anchor = selected ? {name: placeTitle(), site: selected, area: true} :
      {name: '当前地图中心', site: mapCenter};
    let location = anchor;
    const names = [...new Set(data.map(r => r.source))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
    const allRadii = ['0.5', '1', '1.5', '3', '5'].map(k => [k, k + ' 公里内']);
    modal('租金合理性评估',
      '<section class="dc"><div class="dc-grid">' +
        '<div class="dc-spot dc-wide">' +
          field('spot', '对比地点', '<input id="dc-spot" autocomplete="off" placeholder="搜索小区或地铁站" value="' +
            esc(location.name) + '" aria-controls="dc-list">') +
          '<div id="dc-list" hidden></div></div>' +
        select('radius', '对比范围', [], '') +
        select('lease', '租赁方式', [['整租', '整租'], ['合租', '合租一间']], mode === 'room' ? '合租' : '整租') +
        numeric('rent', '月租（元）', {min: 0.01, required: true}) +
        numeric('area', '计价面积（㎡）', {min: 0.01, max: 100000, required: true}) +
        select('kind', '样本类型', market.map(k => [k, k]), typeGroups[type][0]) +
        select('month', '对比时段', [['', '全期'], ...months.map(m => [m, dateLabel(m)])], month) +
        select('source', '样本来源', [['', '全部市场来源'], ...names.map(s => [s, s])], source) +
        select('size', '面积差距', [['', '不限面积'], ['0.2', '上下 20%'], ['0.3', '上下 30%'], ['0.5', '上下 50%']], '') +
      '</div>' +
      '<div class="dc-checks"><label id="dc-use-est"><input id="dc-est" type="checkbox"> 纳入合租户型估算</label>' +
        '<button type="button" class="link" id="dc-reset">恢复地图位置</button></div>' +
      '<div class="dc-note" id="dc-room-note">请填单间月租和对应房间面积。只有手动勾选后，才会加入按户型折算的合租记录。</div>' +
      '<div id="dc-evaluation" aria-live="polite"></div>' +
      '<div class="dc-actions"><button class="action" id="dc-next">带入居住成本</button>' +
        '<button class="link" id="dc-export">导出对比样本</button></div>' +
      '<div class="dc-note">样本按本窗口条件独立筛选。仅使用明确租赁方式的住宅，排除项目均价与已停用记录。跨平台同报价合并计一次，分来源保留原始条数。按主图权重计算，未校正装修、楼层或服务费。</div></section>');

    function setRadius() {
      const choices = location.area ? [['area', '沿用当前选区']] :
        location.estate ? [['estate', '仅该小区或项目']] : [];
      if (!location.area || Number.isFinite(location.site.x) && !location.site.shapes && !location.site.custom) choices.push(...allRadii);
      dc('radius').innerHTML = options(choices, location.area ? 'area' : location.estate ? 'estate' : '1.5');
    }
    function choose(s) {
      location = s;
      dc('spot').value = s.name;
      dc('list').hidden = true;
      setRadius();
      render();
    }
    let matches = [];
    function search() {
      const q = dc('spot').value.trim();
      location = null;
      const found = q ? sites.filter(p => p.name.includes(q)) : [];
      const exact = found.filter(p => p.name === q);
      matches = exact.concat(found.filter(p => p.name !== q)).slice(0, 10);
      if (exact.length === 1) {
        location = exact[0];
        setRadius();
      }
      dc('list').hidden = !q;
      dc('list').innerHTML = matches.map((p, i) =>
        '<button type="button" data-spot="' + i + '">' + esc(p.name) + '<small>' + esc(p.context) +
        ' · ' + p.site.lng.toFixed(4) + ', ' + p.site.lat.toFixed(4) + '</small></button>').join('') ||
        '<div class="dc-note">没有匹配地点</div>';
      render();
    }
    dc('spot').onfocus = e => e.target.select();
    dc('spot').oninput = search;
    dc('list').onpointerdown = e => { if (e.target.closest('[data-spot]')) e.preventDefault() };
    dc('list').onclick = e => {
      const b = e.target.closest('[data-spot]');
      if (b) choose(matches[+b.dataset.spot]);
    };
    dc('spot').onkeydown = e => {
      if (e.isComposing || dc('list').hidden) return;
      if (e.key === 'Enter') {
        e.preventDefault();
        if (matches.length === 1 || location) choose(location || matches[0]);
        else dc('list').querySelector('button')?.focus();
      }
      if (e.key === 'ArrowDown') {
        e.preventDefault();dc('list').querySelector('button')?.focus();
      }
      if (e.key === 'Escape') {e.preventDefault();dc('list').hidden = true}
    };
    dc('spot').closest('.dc-spot').onfocusout = e => {
      if (!e.currentTarget.contains(e.relatedTarget)) dc('list').hidden = true;
    };
    dc('reset').onclick = () => choose(anchor);
    function render() {
      const room = dc('lease').value === '合租';
      dc('area').labels[0].firstElementChild.textContent = room ? '房间面积（㎡）' : '整套面积（㎡）';
      dc('use-est').hidden = !room;
      dc('room-note').hidden = !room;
      const warning = text => { dc('evaluation').innerHTML = '<div class="dc-empty">' + esc(text) + '</div>' };
      const rent = picked('rent'), size = picked('area'), target = rent / size;
      dc('export').disabled = true;
      dc('next').disabled = !Number.isFinite(rent);
      dc('next').onclick = () => cost({name: location?.name || '', rent});
      if (!location) return warning('请从列表选择一个明确的对比地点。');
      if (location.area ? selected.excluded : mapView.at(location.site).excluded) return warning('地点位于租金统计范围外。');
      if (!Number.isFinite(target)) return warning(room ? '请输入单间月租和对应房间面积，勿填整套面积。' : '请输入整套房源的月租和面积，两者均须大于零。');
      const range = dc('radius').value, limit = +dc('size').value;
      function nearby(r) {
        if (range === 'area') return inArea(r);
        if (range === 'estate') return pointKey(r) === pointKey(location.site) && r.name === location.name;
        return dist(location.site, r) <= Number(range);
      }
      const history = data.filter(r => r.leaseMode === dc('lease').value && r.kind === dc('kind').value &&
        (!dc('source').value || r.source === dc('source').value) && (!estimated(r) || (room && dc('est').checked)) &&
        (!limit || Math.abs(r.area - size) <= limit * size + 1e-8) && nearby(r));
      const current = history.filter(r => !dc('month').value || r.month === dc('month').value);
      const d = distribution(current, target);
      const past = dc('month').value ? distribution(history, target) : d;
      let html = '<div class="dc-summary"><div><small>输入单价 · 元/㎡/月</small><b id="dc-unit">' + money(target) + '</b></div>';
      if (d.n) {
        const delta = (target / d.median - 1) * 100;
        html += '<div><small>样本中位数</small><b id="dc-median">' + money(d.median) + '</b></div>' +
          '<div><small>相对中位数</small><b id="dc-delta">' + (delta >= 0 ? '+' : '') + pct(delta) + '</b></div>';
      }
      html += '</div>';
      if (!d.n) {
        html += '<div class="dc-empty">该时段没有可比样本。可调整范围、月份、来源或面积差距。</div>';
      } else {
        html += '<div class="dc-row"><strong id="dc-count">' + d.n + ' 份 · ' + d.points + ' 个点位 · ' + d.bySource.size +
          ' 个来源</strong><span>本期百分位 ' + pct(d.percentile) + '</span></div>';
        if (d.n > 1) {
          html += '<div class="dc-ticks"><span>下四分位 <b>' + money(d.q1) + '</b></span><span>中位数 <b>' + money(d.median) +
            '</b></span><span>上四分位 <b>' + money(d.q3) + '</b></span></div>' +
            '<div class="dc-note">按输入面积折算，中间 50% 样本的月租区间约为 <strong id="dc-band">' +
            money(d.q1 * size) + ' 至 ' + money(d.q3 * size) + ' 元</strong>。</div>';
        }
        if (d.n < 5 || d.bySource.size === 1 || d.points === 1) {
          html += '<div class="dc-warn">' + [d.n < 5 && '样本不足 5 份', d.bySource.size === 1 && '仅有一个来源',
            d.points === 1 && '仅有一个点位'].filter(Boolean).join('，') + '，不能代表周边整体租金。</div>';
        }
        html += '<details class="dc-details"><summary>样本构成 · 估算 ' + d.estimates + ' 份 · 按站定位 ' + d.stations +
          ' 份</summary><div class="dc-note">' + Array.from(d.bySource, ([k, v]) => esc(k) + ' ' + v + ' 条').join('　') +
          '</div></details>';
        dc('export').disabled = false;
        dc('export').onclick = () => download([['日期','地点','行政区','来源','类型','出租方式','面积口径','计价面积','月租','单价','定位精度','同报价组','链接'],
          ...current.map(r => [r.date || r.month,r.name,r.district,r.source,r.kind,r.leaseMode,r.areaBasis,r.area,r.rent,r.price,r.precision,r.jointQuote,r.url])], '租金评估样本');
      }
      if (past.n) html += '<div class="dc-note" id="dc-rank">全期百分位 <strong>' + pct(past.percentile) +
        '</strong> · ' + past.n + ' 份 · ' + dateRange + '。百分位越高，单价在同类样本中越高。同价按中间秩计算。</div>';
      dc('evaluation').innerHTML = html;
    }
    for (const id of ['kind','lease','month','source','radius','size','est']) dc(id).onchange = render;
    dc('rent').oninput = dc('area').oninput = render;
    setRadius();render();
  }
  // Costs are personal inputs. Save only on request, locally, isolated from the demo.
  const storageKey = 'sh-rent.decision.v1.' + (RENT.demo === true ? 'demo' : 'personal');
  const fields = ['rent','fee','utilities','extra','fare','days','oneoff','duration'];
  const moneyFields = fields.filter(k => k !== 'duration' && k !== 'days');
  let plans = [], persistent = true, loaded = false;
  function validPlan(plan) {
    return plan && typeof plan.name === 'string' && plan.name.trim() && plan.name.length <= 70 &&
      moneyFields.every(k => Number.isFinite(plan[k]) && plan[k] >= 0 && plan[k] <= 10000000) &&
      plan.rent > 0 && Number.isInteger(plan.days) && plan.days >= 0 && plan.days <= 31 &&
      Number.isInteger(plan.duration) && plan.duration > 0 && plan.duration <= 1200;
  }
  function loadPlans() {
    if (loaded) return;
    loaded = true;
    try {
      const raw = localStorage.getItem(storageKey);
      if (raw !== null) {
        const saved = JSON.parse(raw);
        if (!Array.isArray(saved) || !saved.every(validPlan)) throw Error('方案格式无效');
        plans = saved;
      }
    } catch { persistent = false }
  }
  function savePlans() {
    if (!persistent) return;
    try {
      if (plans.length) localStorage.setItem(storageKey, JSON.stringify(plans));
      else localStorage.removeItem(storageKey);
    } catch { persistent = false }
  }
  function totals(plan) {
    const cents = k => Math.round(plan[k] * 100);
    const commute = cents('fare') * 2 * plan.days;
    const fixed = cents('rent') + cents('fee') + cents('utilities') + cents('extra') + commute;
    const term = fixed * plan.duration + cents('oneoff');
    return {commute: commute / 100, fixed: fixed / 100, term: term / 100,
      average: term / (plan.duration * 100), amortized: plan.oneoff / plan.duration};
  }

  function cost(seed = {}) {
    loadPlans();
    modal('综合居住成本',
      '<section class="dc"><div class="dc-grid">' +
        field('name', '方案名称', '<input id="dc-name" maxlength="70" placeholder="小区、站点或自定名称">', true) +
        numeric('rent', '月租（元）', {min: 0.01, required: true}) +
        numeric('duration', '居住月数', {value: 12, min: 1, max: 1200, step: 1, required: true}) +
        numeric('fee', '每月物业费（元）') + numeric('utilities', '每月水电燃气（元）') +
        numeric('extra', '其他月支出（元）') + numeric('oneoff', '一次性支出（元）') +
        numeric('fare', '通勤单程费用（元）') + numeric('days', '每月通勤天数', {step: 1, max: 31}) +
        '<div class="dc-wide dc-note">每天往返各一次。未填杂费按 0 元计算。一次性支出可含搬家费和中介费，按居住月数分摊，不含可退押金。</div>' +
      '</div><div id="dc-totals" aria-live="polite"></div>' +
      '<div class="dc-actions"><button class="action" id="dc-save">保存并比较</button>' +
      '<button class="link" id="dc-new">新建方案</button><button class="link" id="dc-copy" hidden>另存一份</button>' +
      '<span id="dc-status" role="status"></span></div>' +
      '<div class="dc-row"><strong>房源比较</strong><div class="dc-commands">' +
      '<button class="link" id="dc-csv">导出 CSV</button><button class="link" id="dc-clear">清空方案</button></div></div>' +
      '<div class="dc-confirm" id="dc-confirm" hidden><span>清空本机已保存的全部方案？</span>' +
        '<button class="link" id="dc-cancel">取消</button><button id="dc-remove-all" class="action">确定清空</button></div>' +
      '<div id="dc-board"></div><div id="dc-storage" class="dc-note"></div></section>');
    let editing = -1;
    dc('name').value = (seed.name || (selected ? placeTitle() : '')).slice(0, 70);
    if (seed.rent) dc('rent').value = seed.rent;
    const current = () => {
      const result = {name: dc('name').value.trim()};
      for (const k of fields) result[k] = picked(k);
      return result;
    };
    function calculate() {
      const input = current();
      dc('status').textContent = '';
      dc('confirm').hidden = true;
      const validNumbers = fields.every(k => Number.isFinite(input[k]));
      dc('save').disabled = !validNumbers || !input.name;
      dc('copy').disabled = dc('save').disabled;
      const badCommute = input.fare > 0 && input.days === 0;
      if (badCommute) dc('save').disabled = dc('copy').disabled = true;
      if (!validNumbers || badCommute) {
        dc('totals').innerHTML = '<div class="dc-empty">' + (badCommute ?
          '已填写单程费用，请补充每月通勤天数。' :
          '请输入正数月租和整数居住月数。各项支出须为非负金额，通勤天数为 0 至 31 的整数。') + '</div>';
        return;
      }
      const t = totals(input);
      dc('totals').innerHTML = '<div class="dc-summary"><div><small>月均成本（元）</small><b id="dc-average">' +
        money(t.average) + '</b></div><div><small>每月通勤（元）</small><b id="dc-commute">' + money(t.commute) +
        '</b></div><div><small>' + input.duration + ' 个月合计（元）</small><b id="dc-term">' + money(t.term) +
        '</b></div></div><div class="dc-note">每月固定开销 ' + money(t.fixed) + ' 元，加一次性支出月均 ' +
        money(t.amortized) + ' 元。' + (input.name ? '' : '填写方案名称后可以保存。') + '</div>';
    }
    function reset(plan, index = -1) {
      editing = index;
      dc('save').textContent = editing < 0 ? '保存并比较' : '更新方案';
      dc('copy').hidden = editing < 0;
      dc('name').value = plan ? plan.name : '';
      for (const k of fields) dc(k).value = plan ? plan[k] : (k === 'duration' ? 12 : '');
      calculate();
    }
    const ordered = () => plans.map((plan, index) => ({plan,index,...totals(plan)}))
      .sort((a, b) => a.average - b.average);
    function board() {
      const items = ordered();
      dc('storage').textContent = persistent ?
        '手动保存的方案仅保留在当前浏览器。清除浏览器数据或改变打开方式后，请以导出的 CSV 为准。' :
        '浏览器存储不可用，当前页面中的方案请先导出 CSV。';
      dc('clear').disabled = dc('csv').disabled = !items.length;
      if (!items.length) {
        dc('board').innerHTML = '<div class="dc-note">保存两套及以上方案后，按月均成本排序并显示每月差额。</div>';
        return;
      }
      dc('board').innerHTML = '<div class="dc-table" tabindex="0" role="region" aria-label="按月均成本升序比较"><table>' +
        '<thead><tr><th>方案</th><th>月租</th><th>通勤/月</th><th>月均成本</th><th>比最低月均多</th><th>操作</th></tr></thead><tbody>' +
        items.map(({plan,index,commute,average}, i) =>
          '<tr><td>' + esc(plan.name) + '<small>' + plan.duration + ' 个月 · 元</small></td><td>' +
          money(plan.rent) + '</td><td>' + money(commute) + '</td><td><b>' + money(average) + '</b></td><td>' +
          (i ? '+' + money(average - items[0].average) : '—') + '</td><td><div class="dc-commands">' +
          '<button class="link" data-edit="' + index + '" aria-label="编辑 ' + esc(plan.name) + '">编辑</button>' +
          '<button class="link" data-remove="' + index + '" aria-label="删除 ' + esc(plan.name) + '">删除</button></div></td></tr>'
        ).join('') + '</tbody></table></div>';
      for (const b of dc('board').querySelectorAll('[data-edit]')) b.onclick = () => {
        const index = Number(b.dataset.edit);
        reset(plans[index], index);
        dc('name').focus();
        $('modal').scrollTop = 0;
      };
      for (const b of dc('board').querySelectorAll('[data-remove]')) b.onclick = () => {
        const index = Number(b.dataset.remove);
        plans.splice(index, 1);
        if (editing === index) reset();
        if (editing > index) editing--;
        dc('confirm').hidden = true;
        savePlans();board();
        dc('status').textContent = '已删除方案';
      };
    }
    function commit(index) {
      const entry = current();
      if (dc('save').disabled || !validPlan(entry)) return;
      if (index < 0) plans.push(entry);
      else plans[index] = entry;
      savePlans();board();
      reset(entry, index < 0 ? plans.length - 1 : index);
      dc('status').textContent = (index < 0 ? '已添加' : '已更新') + '，共 ' + plans.length + ' 个方案';
    }
    dc('save').onclick = () => commit(editing);
    dc('copy').onclick = () => commit(-1);
    dc('new').onclick = () => {reset();dc('name').focus()};
    dc('clear').onclick = () => {dc('confirm').hidden = false;dc('cancel').focus()};
    dc('cancel').onclick = () => {dc('confirm').hidden = true;dc('clear').focus()};
    dc('remove-all').onclick = () => {
      plans = [];
      savePlans();board();reset();
      dc('status').textContent = '已清空方案';
    };
    dc('csv').onclick = () => {
      const items = ordered();
      download([['方案','月租','每月物业','每月水电燃气','其他月支出','单程通勤费','每月通勤天数','每月通勤费','一次性支出','居住月数','一次性支出月均','月均成本','比最低月均多','居住期合计'],
        ...items.map(({plan,commute,amortized,average,term}) => [plan.name,plan.rent,plan.fee,plan.utilities,plan.extra,
          plan.fare,plan.days,commute,plan.oneoff,plan.duration,amortized.toFixed(2),average.toFixed(2),
          (average-items[0].average).toFixed(2),term.toFixed(2)])], '居住成本');
    };
    for (const k of ['name', ...fields]) dc(k).oninput = calculate;
    calculate();board();
  }
  window.DecisionTools = {assess, cost};
})();
