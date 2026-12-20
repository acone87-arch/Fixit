// Раздел и окно внутри паспорта/наряда используют одну сессию Pulse.
window.PulseKnowledge = (() => {
  const kinds = ['Инструкция', 'Схема', 'Фото узла', 'Шильдик'];
  const brands = ['Miele', 'ASKO', 'DEXP'];
  const fold = value => String(value || '').toLocaleLowerCase('ru').replace(/ё/g, 'е').replace(/[\s._-]+/g, '');
  const action = (id, label, primary = false) => `<button type="button" class="btn btn-${primary ? 'primary' : 'secondary'}" data-do="${id}">${label}</button>`;
  const options = (values, active) => values.map(v => `<option ${v === active ? 'selected' : ''}>${esc(v)}</option>`).join('');
  const picture = 'image/jpeg,image/png,image/webp';
  let cleanup;
  const close = () => { cleanup?.(); cleanup = null; };

  async function render(host, scope = {}) {
    close();
    const admin = ['admin', 'owner'].includes(state.me.role);
    const requestId = scope.request_id;
    const suffix = '?' + new URLSearchParams(scope);
    const overlay = !host;
    const root = document.createElement(overlay ? 'dialog' : 'section');
    root.className = 'kb';
    root.setAttribute('aria-label', 'База знаний');

    if (overlay) {
      document.body.append(root);
      root.addEventListener('cancel', e => { e.preventDefault(); close(); });
      root.showModal();
    } else host.replaceChildren(root);
    const urls = new Set();
    function track(blob) {
      const url = URL.createObjectURL(blob);
      urls.add(url);
      return url;
    }
    const el = selector => root.querySelector(selector);
    const bind = (id, fn) => {
      const btn = el(`[data-do="${id}"]`);
      if (btn) btn.onclick = fn;
    };
    let frame = 0, filter = '', kind = '', brand = '', matches = null, sample, request, data, machine;
    let message = '', speaking = false;
    const silence = () => { if (speaking) window.speechSynthesis?.cancel(); speaking = false; };
    cleanup = () => {
      silence();
      urls.forEach(url => URL.revokeObjectURL(url));
      if (overlay) root.close();
      root.remove();
    };
    const error = e => {
      if (!el('.kb-error')) return;
      el('.kb-error').textContent = e.message === 'Failed to fetch'
        ? 'Нет связи с сервером. Проверьте подключение и повторите.'
        : (e.message?.startsWith('[') ? 'Проверьте заполнение полей.' : e.message || 'Не удалось выполнить действие');
      el('.kb-error').scrollIntoView({block:'nearest'});
    };
    function screen(title, html, back, focusMode = false) {
      silence();
      frame++;
      root.classList.toggle('kb-focus', focusMode);
      root.innerHTML = `<div class="kb-heading"><div>${back ? action('back', 'Назад') : '<span class="kb-symbol" aria-hidden="true"></span>'}
        <h1>${esc(title)}</h1></div>${overlay ? action('close', 'Закрыть') : ''}</div>
        <div class="kb-error" role="alert"></div>${html}`;
      bind('back', back);
      bind('close', close);
      root.scrollTop = 0;
      if (!overlay) root.scrollIntoView({block:'start'});
    }
    async function reload() {
      screen('База знаний', '<p>Загружаем материалы…</p>');
      try {
        [data, request] = await Promise.all([api('/knowledge' + suffix),
          requestId ? api('/service-requests/' + requestId) : null]);
        if (!root.isConnected) return;
        machine = data.machine;
        matches = null;
        list();
      } catch (e) {
        screen('База знаний', action('reload', 'Повторить'));
        bind('reload', reload);
        error(e);
      }
    }
    function list() {
      const context = machine ? `<section class="kb-unit"><div>
        <span class="kb-label">${request ? 'Заявка SR-' + String(request.number).padStart(5, '0') : 'Паспорт оборудования'}</span>
        <h2>${esc([machine.brand, machine.model].filter(Boolean).join(' ') || machine.name)}</h2>
        <span>Серийный номер · ${esc(machine.serial || 'не указан')}</span>
        ${request ? `<p>${esc(request.description || request.title)}</p>` : ''}
        ${!machine.model || !machine.brand ? '<p>Для подбора инструкций укажите марку и модель в паспорте.</p>' : ''}
        </div><div class="kb-actions">${action('compare','Сравнить фото')}${request ? action('log','Разбор заявки · ' + data.history.length) : ''}</div>
        </section>` : '';
      const filters = [...new Set([...brands, ...data.items.map(g => g.brand)])];
      screen('База знаний', `${context}
        <div class="kb-toolbar"><label class="kb-query"><span class="kb-search" aria-hidden="true"></span>
          <input type="search" aria-label="Поиск по материалам" placeholder="Модель, узел, симптом или код ошибки" value="${esc(filter)}"></label>
          ${admin ? action('new','Добавить материал', true) : ''}</div>
        <div class="kb-filters">${machine ? '' : `<select aria-label="Производитель" id="kb-brand"><option value="">Все марки</option>${options(filters, brand)}</select>`}
        <select id="kb-kind" aria-label="Тип материала"><option value="">Все материалы</option>${options(machine ? kinds : kinds.slice(0,3), kind)}</select>
        ${action('reset','Сбросить')}</div>
        <div role="status" class="kb-message">${esc(message)}</div>
        ${sample ? `<div class="kb-sample"><img alt="Ваш снимок" src="${sample.url}"><div>${matches?.length ? 'Похожие ракурсы. Сверьте узел и модификацию по источнику.' : matches ? 'Похожих снимков нет. Проверьте подписи и найдите узел вручную.' : 'Снимок для сравнения'}
        <div class="kb-actions">${request && data.writable && !sample.saved ? action('attach','Добавить фото в заявку') : ''}${action('clear','Убрать снимок')}</div></div></div>` : ''}
        <div class="kb-count"></div><div class="kb-grid"></div>
        ${!machine ? '<p class="kb-help">Шильдики доступны в паспорте конкретной машины. Для сравнения фото откройте базу знаний из паспорта или заявки.</p>' : ''}
        <input hidden id="kb-camera" type="file" accept="${picture}" capture="environment">
        <input hidden id="kb-gallery" type="file" accept="${picture}">
        <div class="kb-actions" id="kb-source" hidden>${action('camera','Сделать снимок')}${action('gallery','Из галереи')}</div>`);
      message = '';
      const source = el('#kb-source');
      el('.kb-toolbar').before(source);
      bind('compare', () => { source.hidden = !source.hidden; });
      for (const id of ['camera','gallery']) {
        const input = el('#kb-' + id);
        bind(id, () => input.click());
        input.onchange = async () => {
          const file = input.files[0];
          if (!file) return;
          const before = frame;
          source.hidden = true;
          el('.kb-message').textContent = 'Сравниваем с фотографиями этой модели…';
          try {
            const optimized = await optimizePhoto(file);
            const form = new FormData();
            form.append('file', optimized);
            const ids = await api('/knowledge/compare' + suffix, {method:'POST', body:form});
            if (frame !== before || !root.isConnected) return;
            if (sample) { URL.revokeObjectURL(sample.url); urls.delete(sample.url); }
            sample = {file:optimized, url:track(optimized)};
            matches = ids;
            filter = kind = '';
            list();
          } catch (e) { el('.kb-message').textContent = ''; error(e); }
        };
      }
      bind('clear', () => {
        URL.revokeObjectURL(sample.url);
        urls.delete(sample.url);
        sample = matches = null;
        list();
      });
      bind('attach', async e => {
        const item = sample;
        e.currentTarget.disabled = true;
        try {
          await uploadServiceRequestAttachment(requestId, 'diagnostic', item.file);
          item.saved = true;
          if (item === sample && root.isConnected) { message = 'Снимок добавлен к заявке.'; list(); }
        } catch (e) { list(); error(e); }
      });
      bind('new', () => edit());
      bind('log', logs);
      bind('reset', () => { filter = brand = kind = ''; matches = null; list(); });
      el('.kb-query input').oninput = e => { filter = e.target.value; matches = null; results(); };
      if (!machine) el('#kb-brand').onchange = e => { brand = e.target.value; results(); };
      el('#kb-kind').onchange = e => { kind = e.target.value; matches = null; results(); };
      results();
    }
    function results() {
      const tokens = filter.trim().split(/\s+/).map(fold);
      const rows = data.items.filter(g => {
        const text = fold([g.brand,g.model,g.variant,g.title,g.part,g.symptoms,g.source,...g.steps].join(' '));
        return (!brand || fold(brand) === fold(g.brand)) && (!kind || g.kind === kind)
          && (!matches?.length || matches.includes(g.id)) && tokens.every(t => text.includes(t));
      });
      if (matches?.length) rows.sort((a,b) => matches.indexOf(a.id) - matches.indexOf(b.id));
      el('.kb-count').textContent = 'Материалов · ' + rows.length;
      el('.kb-grid').innerHTML = rows.map((g,i) => `<button type="button" class="kb-tile" data-index="${i}">
        <span class="kb-line"><span class="kb-kind">${esc(g.kind)}</span><span>${g.published ? 'Версия ' + g.revision : 'Черновик'}</span></span>
        <strong>${esc(g.title)}</strong><b>${esc([g.brand,g.model,g.variant].filter(Boolean).join(' · '))}</b>
        <span>${esc([g.part,g.symptoms].filter(Boolean).join(' · '))}</span>
        <span class="kb-meta">${[g.steps.length ? 'Шагов · ' + g.steps.length : '', g.media ? g.media === 'application/pdf' ? 'PDF' : 'Фото' : '',data.history.some(h=>h.guide_id===g.id) ? 'Есть отметки' : ''].filter(Boolean).join('　')}</span>
        </button>`).join('') || `<div class="kb-empty"><h2>${data.items.length ? 'Ничего не найдено' : 'Пока нет доступных материалов'}</h2>
        <p>${data.items.length ? 'Измените запрос или сбросьте фильтры.' : admin ? 'Добавьте инструкцию, схему или фото узла. Укажите точную модель и источник.' : 'Сверьте шильдик и запросите у администратора инструкцию для этой модели.'}</p></div>`;
      root.querySelectorAll('[data-index]').forEach(btn => btn.onclick = () => read(rows[btn.dataset.index]));
    }
    function logs() {
      screen('Разбор заявки', `<div class="kb-flow">${data.history.map(h => `<article class="kb-box">
        <span class="kb-label">${esc(h.author)} · ${fmtDate(h.created)}</span><h2>${esc(h.title)} · версия ${h.revision}</h2>
        <p>${esc(h.note)}</p><details><summary>Выполнено ${h.checked.length} из ${h.steps.length}</summary>
        <ul>${h.checked.map(i => `<li>${esc(h.steps[i])}</li>`).join('')}</ul><small>Источник · ${esc(h.source)}</small></details>
        </article>`).join('') || '<p>Отметок ещё нет. Выберите инструкцию и сохраните результат проверки.</p>'}</div>`, list);
    }

    function pin(point) {
      return point ? `<i class="kb-pin" aria-label="Место установки" style="left:${Number(point.x)}%;top:${Number(point.y)}%"></i>` : '';
    }
    function edit(g = {}) {
      const field = (name,label,limit,required = false,extra = '') => `<label>${label}<input name="${name}" maxlength="${limit}" value="${esc(g[name] || machine?.[name] || '')}" ${required?'required':''} ${extra}></label>`;
      const area = (name,label,max,rows = 2) => `<label>${label}<textarea rows="${rows}" maxlength="${max}" name="${name}">${esc(Array.isArray(g[name]) ? g[name].join('\n') : g[name])}</textarea></label>`;
      const types = g.equipment_id ? ['Шильдик'] : machine && !g.id ? kinds : kinds.slice(0,3);
      screen(g.id ? 'Обновление материала' : 'Новый материал', `<form class="kb-flow kb-box">
        <div class="kb-fields"><label>Тип материала<select name="kind">${options(types,g.kind)}</select></label>
        ${field('title','Название',200,true)}
        ${field('brand','Производитель',255,true,'list="kb-brands"')}<datalist id="kb-brands">${options(brands)}</datalist>
        ${field('model','Точная модель',255,true)}${field('variant','Модификация или диапазон серий',255)}
        ${field('part','Узел или деталь',200)}</div>
        <div class="kb-notice" id="kb-scope"></div>
        ${field('symptoms','Симптомы и коды ошибок',700)}
        ${field('source','Источник, редакция и страница',500,true)}
        ${area('warning','Предупреждения',1500)}
        ${area('steps','Действия по порядку, каждое с новой строки',72000,5)}
        <label>${g.media ? 'Заменить файл или оставить текущий' : 'Приложить файл'} · до 8 МБ
        <input type="file" name="file" accept="${picture},application/pdf"></label>
        <div class="kb-map" hidden></div>
        <label class="kb-check"><input type="checkbox" name="published" ${g.published?'checked':''}>Проверено по источнику. Открыть мастерам</label>
        <button class="btn btn-primary" type="submit">${g.id ? 'Сохранить новую версию' : 'Сохранить материал'}</button>
        </form>`, list);
      const form = el('form');
      const visibility = () => {
        const plate = form.elements.kind.value === 'Шильдик';
        el('#kb-scope').textContent = plate ? 'Этот снимок доступен только в контексте выбранной машины.' :
          'Общий материал для всей модели. Не прикладывайте шильдики и данные клиента.';
        form.elements.file.accept = picture + (plate || form.elements.kind.value === 'Фото узла' ? '' : ',application/pdf');
      };
      let marker = g.marker || null;
      const map = el('.kb-map');
      let version = 0;
      async function preview() {
        const serial = ++version;
        const file = form.elements.file.files[0];
        map.hidden = true;
        map.replaceChildren();
        if (form.elements.kind.value === 'Шильдик' || !(file ? file.type : g.media)?.startsWith('image/')) {
          marker = null;
          return;
        }
        try {
          const image = file || await apiBlob('/knowledge/' + g.id + '/file' + suffix);
          if (!map.isConnected || serial !== version) return;
          const url = track(image);
          map.hidden = false;
          map.innerHTML = `<p>Коснитесь проверенного места установки на фото. Укажите название детали в поле «Узел или деталь».</p>
            <span class="kb-reference"><img alt="Эталон для разметки" src="${url}">${pin(marker)}</span>
            <div>${action('unpin','Убрать метку')}</div>`;
          const img = map.querySelector('img');
          img.onclick = e => {
            const rect = img.getBoundingClientRect();
            marker = {x: 100 * (e.clientX-rect.left)/rect.width, y: 100 * (e.clientY-rect.top)/rect.height};
            map.querySelector('.kb-pin')?.remove();
            img.insertAdjacentHTML('afterend', pin(marker));
          };
          bind('unpin', () => { marker = null; map.querySelector('.kb-pin')?.remove(); });
        } catch (e) { error(e); }
      }
      form.elements.file.onchange = () => { marker = null; preview(); };
      form.elements.kind.onchange = () => { visibility(); preview(); };
      preview();
      visibility();
      form.onsubmit = async e => {
        e.preventDefault();
        const values = Object.fromEntries(new FormData(form));
        const file = values.file;
        delete values.file;
        values.published = !!values.published;
        values.marker = marker;
        values.steps = values.steps.split('\n').map(s=>s.trim()).filter(Boolean);
        if (values.steps.length > 60) return error(new Error('В одном материале допустимо до 60 шагов.'));
        const body = new FormData();
        body.set('payload', JSON.stringify(values));
        if (file.size) body.set('file', file);
        if (values.kind === 'Шильдик') body.set('equipment_id', machine.id);
        if (g.id) body.set('previous', g.id);
        const submit = el('[type=submit]');
        submit.disabled = true;
        try {
          await api('/knowledge', {method:'POST',body});
          if (!root.isConnected) return;
          filter = kind = brand = '';
          message = values.published ? 'Материал доступен мастерам.' : 'Сохранено в черновиках.';
          await reload();
        } catch (e) { submit.disabled = false; error(e); }
      };
    }

    async function media(g) {
      if (!g.media) return;
      const box = el('.kb-media');
      try {
        const blob = await apiBlob('/knowledge/' + g.id + '/file' + suffix);
        if (!box.isConnected) return;
        const url = track(blob);
        box.innerHTML = g.media === 'application/pdf'
          ? `<a href="${url}" class="btn btn-secondary" download="Fixit.pdf">Скачать PDF</a>`
          : `<figure><span class="kb-reference"><img alt="Материал из базы знаний" src="${url}">${pin(g.marker)}</span><figcaption>${g.marker ? 'Место установки · ' + esc(g.part) : 'Источник'}</figcaption></figure>
          ${sample ? `<figure><img alt="Фотография мастера" src="${sample.url}"><figcaption>Ваш снимок</figcaption></figure>` : ''}`;
        box.querySelectorAll('img').forEach(img => img.onclick = () => img.closest('figure').classList.toggle('kb-large'));
      } catch (e) { box.textContent = 'Не удалось получить файл. Проверьте соединение и актуальность версии.'; }
    }

    function read(g) {
      const last = data.history.find(h => h.guide_id === g.id);
      const done = new Set(last?.checked || []);
      let note = last?.note || '', verified = false, step = Math.max(0, g.steps.findIndex((_,i)=>!done.has(i)));
      const record = data.writable && g.published && !g.equipment_id;
      const notice = g.warning ? `<aside class="kb-notice"><b>Внимание</b> · ${esc(g.warning)}</aside>` : '';
      const model = [g.brand, g.model, g.variant].filter(Boolean).join(' · ');
      const source = `<p class="kb-help">Источник · ${esc(g.source)} · Версия ${g.revision}</p>`;
      function draw(focus = false) {
        const check = (s,i) => `<label class="kb-step"><input type="checkbox" data-step="${i}" ${done.has(i)?'checked':''} ${verified ? '' : 'disabled'}>
          <span><small>Шаг ${i+1}</small>${esc(s)}</span></label>`;
        const controls = record ? action('save','Сохранить в заявке',true) : '';
        screen(focus ? `Шаг ${step + 1} из ${g.steps.length}` : g.title,
          `<div class="kb-flow"><div class="kb-line"><strong>${esc(model)}</strong>${admin && !focus ? action('edit','Изменить') : ''}</div>
          ${!g.published ? '<aside class="kb-notice">Черновик. Не использовать для ремонта.</aside>' : ''}
          ${!focus ? `<div>${esc([g.part,g.symptoms].filter(Boolean).join(' · '))}${source}</div>` : ''}
          ${notice}
          ${g.equipment_id ? '' : `<label class="kb-check"><input id="kb-confirm" type="checkbox" ${verified?'checked':''}>Модель и модификация сверены с шильдиком и источником</label>`}
          ${!focus ? '<div class="kb-media"></div>' : ''}
          ${focus ? `${check(g.steps[step],step)}
            <div class="kb-actions">${action('prev','Предыдущий')}${action('next','Следующий',true)}${'speechSynthesis' in window ? action('say','Озвучить') : ''}${controls}</div>`
          : `${g.steps.length ? `<div class="kb-line"><b id="kb-progress"></b>${action('focus','По одному шагу')}</div>
            <div class="kb-flow">${g.steps.map(check).join('')}</div>` : ''}
            ${record ? `<label>Заметка к разбору<textarea rows="3" maxlength="2000" id="kb-note">${esc(note)}</textarea></label>${controls}` :
              g.steps.length ? '<small>Просмотр без сохранения. Для записи отметок откройте действующую заявку.</small>' : ''}`}
          <div class="kb-message" role="status"></div>
          ${focus ? '<div class="kb-media"></div>' : ''}
          ${focus ? source : ''}</div>`, focus ? () => draw() : list, focus);
        media(g);
        const update = () => {
          if (el('#kb-progress')) el('#kb-progress').textContent = `Выполнено ${done.size} из ${g.steps.length}`;
          root.querySelectorAll('[data-step],[data-do=save],[data-do=focus]').forEach(x=> x.disabled = !verified);
        };
        if (el('#kb-confirm')) el('#kb-confirm').onchange = e => { verified=e.target.checked; update(); };
        if (el('#kb-note')) el('#kb-note').oninput = e => { note = e.target.value; };
        root.querySelectorAll('[data-step]').forEach(input=>input.onchange=()=>{
          const i = Number(input.dataset.step);
          if (input.checked) done.add(i); else done.delete(i);
          update();
        });
        bind('edit',()=>edit(g));
        bind('focus',()=>draw(true));
        bind('prev',()=>{ if (step > 0) { step--; draw(true); } });
        bind('next',()=>{ if (step+1 < g.steps.length) { step++; draw(true); } else draw(); });
        if (focus) {
          el('[data-do=prev]').disabled = !step;
          if (step+1 === g.steps.length) el('[data-do=next]').textContent = 'К списку шагов';
        }
        bind('say',()=>{
          silence();
          const phrase = new SpeechSynthesisUtterance([g.warning,g.steps[step]].filter(Boolean).join('. '));
          phrase.lang='ru-RU';
          speaking = true;
          window.speechSynthesis.speak(phrase);
        });
        bind('save', async () => {
          const previous = data.history.find(h=>h.guide_id===g.id)?.id || 0;
          const body = JSON.stringify({guide_id:g.id, checked:[...done], note, verified, previous});
          const button = el('[data-do=save]');
          button.disabled = true;
          try {
            const saved = await api('/knowledge/requests/' + requestId, {method:'POST',body});
            data.history.unshift(saved);
            if (button.isConnected) el('.kb-message').textContent = 'Отметки и заметка сохранены в разборе заявки.';
          } catch (e) { error(e); } finally { button.disabled = !verified; }
        });
        update();
      }
      draw();
    }
    await reload();
  }

  document.addEventListener('click', event => {
    const button = event.target.closest?.('[data-kb-request],[data-kb-equipment]');
    if (!button) return;
    const {kbRequest, kbEquipment} = button.dataset;
    render(null, kbRequest ? {request_id:kbRequest} : {equipment_id:kbEquipment});
  });
  return {render,close};
})();
