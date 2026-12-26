/* ==========================================================================
   EcoTrack Scroll-Scrub Storytelling & Chart Timeline Scrubber
   ========================================================================== */
(function () {
  'use strict';

  var prefersReduced = window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function initScrollScrub() {
    var root = document.documentElement;
    var scrubNodes = Array.prototype.slice.call(document.querySelectorAll('[data-scrub]'));
    var railStops = Array.prototype.slice.call(document.querySelectorAll('[data-rail-target]'));
    var railFill = document.getElementById('ecoRailFill');
    var ticking = false;

    function clamp01(v) {
      return v < 0 ? 0 : (v > 1 ? 1 : v);
    }

    function updateFrame() {
      ticking = false;
      var scrollY = window.scrollY || window.pageYOffset || 0;
      var maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      var pageProgress = clamp01(scrollY / maxScroll);
      root.style.setProperty('--scroll-progress', pageProgress.toFixed(4));

      if (railFill) {
        railFill.style.transform = 'scaleY(' + pageProgress.toFixed(4) + ')';
      }

      var vh = window.innerHeight || 800;

      for (var i = 0; i < scrubNodes.length; i++) {
        var el = scrubNodes[i];
        var rect = el.getBoundingClientRect();
        var mode = el.getAttribute('data-scrub') || 'viewport';
        var progress = 0;

        if (mode === 'sticky') {
          var travel = Math.max(1, rect.height - vh);
          progress = clamp01(-rect.top / travel);
        } else {
          var span = Math.max(1, vh * 0.85 + rect.height * 0.45);
          progress = clamp01((vh * 0.92 - rect.top) / span);
        }

        if (prefersReduced) progress = 1;
        el.style.setProperty('--scrub', progress.toFixed(4));

        var paths = el.querySelectorAll('[data-scrub-draw]');
        for (var p = 0; p < paths.length; p++) {
          var path = paths[p];
          if (!path._ecoLen && typeof path.getTotalLength === 'function') {
            path._ecoLen = path.getTotalLength();
            path.style.strokeDasharray = path._ecoLen;
          }
          if (path._ecoLen) {
            var startAt = parseFloat(path.getAttribute('data-scrub-start') || '0');
            var endAt = parseFloat(path.getAttribute('data-scrub-end') || '1');
            var minDraw = parseFloat(path.getAttribute('data-scrub-min') || '0');
            var localP = clamp01((progress - startAt) / Math.max(0.01, endAt - startAt));
            var drawRatio = minDraw + (1 - minDraw) * localP;
            path.style.strokeDashoffset = (path._ecoLen * (1 - drawRatio)).toFixed(2);
          }
        }

        if (el._lastScrub !== progress) {
          el._lastScrub = progress;
          el.dispatchEvent(new CustomEvent('eco:scrub', { detail: { progress: progress } }));
        }
      }

      if (railStops.length) {
        var activeIdx = 0;
        for (var r = 0; r < railStops.length; r++) {
          var id = railStops[r].getAttribute('data-rail-target');
          var target = document.getElementById(id);
          if (target && target.getBoundingClientRect().top <= vh * 0.45) {
            activeIdx = r;
          }
        }
        for (var k = 0; k < railStops.length; k++) {
          railStops[k].classList.toggle('active', k === activeIdx);
        }
      }
    }

    function requestUpdate() {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(updateFrame);
      }
    }

    window.addEventListener('scroll', requestUpdate, { passive: true });
    window.addEventListener('resize', requestUpdate, { passive: true });

    var railTrack = document.getElementById('ecoRailTrack');
    if (railTrack) {
      var dragging = false;
      function scrubToClientY(clientY) {
        var box = railTrack.getBoundingClientRect();
        var ratio = clamp01((clientY - box.top) / Math.max(1, box.height));
        var maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
        window.scrollTo({ top: ratio * maxScroll, behavior: 'auto' });
      }
      railTrack.addEventListener('pointerdown', function (e) {
        dragging = true;
        if (railTrack.setPointerCapture) railTrack.setPointerCapture(e.pointerId);
        scrubToClientY(e.clientY);
      });
      railTrack.addEventListener('pointermove', function (e) {
        if (dragging) scrubToClientY(e.clientY);
      });
      railTrack.addEventListener('pointerup', function () { dragging = false; });
      railTrack.addEventListener('pointercancel', function () { dragging = false; });
    }

    updateFrame();
  }

  function initReveals() {
    var nodes = document.querySelectorAll('.eco-reveal');
    if (!nodes.length) return;
    if (prefersReduced || !('IntersectionObserver' in window)) {
      nodes.forEach(function (n) { n.classList.add('is-visible'); });
      return;
    }
    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          obs.unobserve(entry.target);
        }
      });
    }, { threshold: 0.1 });
    nodes.forEach(function (n) { obs.observe(n); });
  }

  function attachChartScrubber(opts) {
    var container = typeof opts.container === 'string'
      ? document.getElementById(opts.container)
      : opts.container;
    var chart = opts.chart;
    if (!container || !chart) return null;

    var state = {
      labels: (opts.labels || chart.data.labels || []).slice(),
      values: (opts.values || (chart.data.datasets[0] && chart.data.datasets[0].data) || []).slice(),
      unit: opts.unit || 'kg CO\u2082',
      dark: !!opts.dark
    };

    if (!state.labels.length) {
      container.style.display = 'none';
      return null;
    }

    container.className = 'studio-scrubber' + (state.dark ? ' dark' : '');
    container.innerHTML =
      '<div class="scrubber-head">' +
        '<span class="scrubber-kicker">Timeline Scrub</span>' +
        '<div class="scrubber-readout">' +
          '<span class="scrubber-month" data-role="month"></span>' +
          '<span class="scrubber-val" data-role="val"></span>' +
          '<span class="scrubber-delta" data-role="delta"></span>' +
        '</div>' +
      '</div>' +
      '<input class="scrub-range" type="range" min="0" max="' + (state.labels.length - 1) + '" value="' + (state.labels.length - 1) + '" step="1" aria-label="Scrub timeline month" />' +
      '<div class="scrubber-ticks" data-role="ticks"></div>';

    var range = container.querySelector('.scrub-range');
    var monthEl = container.querySelector('[data-role="month"]');
    var valEl = container.querySelector('[data-role="val"]');
    var deltaEl = container.querySelector('[data-role="delta"]');
    var ticksEl = container.querySelector('[data-role="ticks"]');

    function renderTicks(activeIdx) {
      ticksEl.innerHTML = '';
      state.labels.forEach(function (lbl, idx) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'scrub-tick' + (idx === activeIdx ? ' active' : '');
        btn.textContent = lbl.split(' ')[0];
        btn.addEventListener('click', function () { selectIndex(idx); });
        ticksEl.appendChild(btn);
      });
    }

    function selectIndex(idx) {
      var maxIdx = Math.max(0, state.labels.length - 1);
      var clamped = Math.max(0, Math.min(maxIdx, idx));
      range.min = 0;
      range.max = maxIdx;
      range.value = clamped;
      range.setAttribute('aria-valuemin', '0');
      range.setAttribute('aria-valuemax', String(maxIdx));
      range.setAttribute('aria-valuenow', String(clamped));
      range.setAttribute('aria-valuetext', state.labels[clamped] || '');
      var pct = maxIdx === 0 ? 100 : (clamped / maxIdx) * 100;
      range.style.setProperty('--scrub-pct', pct + '%');

      var val = Number(state.values[clamped] || 0);
      monthEl.textContent = state.labels[clamped];
      valEl.textContent = val.toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' ' + state.unit;

      if (clamped > 0) {
        var prev = Number(state.values[clamped - 1] || 0);
        if (prev > 0) {
          var diffPct = ((val - prev) / prev) * 100;
          var sign = diffPct > 0 ? '+' : '';
          deltaEl.textContent = sign + diffPct.toFixed(1) + '% vs prior';
          deltaEl.style.color = diffPct > 0 ? '#dc2626' : '#047857';
        } else {
          deltaEl.textContent = val > 0 ? 'Reporting resumed' : 'No prior data';
          deltaEl.style.color = 'var(--ink-3)';
        }
      } else {
        deltaEl.textContent = 'Window start';
        deltaEl.style.color = 'var(--ink-3)';
      }

      var ticks = ticksEl.querySelectorAll('.scrub-tick');
      ticks.forEach(function (t, i) { t.classList.toggle('active', i === clamped); });

      if (chart && chart.data && chart.data.datasets[0]) {
        var ds = chart.data.datasets[0];
        var activeColor = state.dark ? '#34d399' : '#0c6244';
        if (chart.config.type === 'line') {
          ds.pointRadius = state.labels.map(function (_, i) { return i === clamped ? 6.5 : 3.5; });
          ds.pointBackgroundColor = state.labels.map(function (_, i) {
            return i === clamped ? '#ffffff' : activeColor;
          });
          ds.pointBorderColor = activeColor;
          ds.pointBorderWidth = state.labels.map(function (_, i) { return i === clamped ? 2.5 : 1.5; });
        } else if (chart.config.type === 'bar') {
          ds.backgroundColor = state.labels.map(function (_, i) {
            return i === clamped ? 'rgba(12, 98, 68, 0.85)' : 'rgba(12, 98, 68, 0.22)';
          });
          ds.borderColor = activeColor;
        }
        chart.setActiveElements([{ datasetIndex: 0, index: clamped }]);
        if (chart.tooltip && typeof chart.tooltip.setActiveElements === 'function') {
          chart.tooltip.setActiveElements([{ datasetIndex: 0, index: clamped }], { x: 0, y: 0 });
        }
        chart.update('none');
      }
    }

    range.addEventListener('input', function () {
      selectIndex(parseInt(range.value, 10));
    });

    range.addEventListener('keydown', function (e) {
      var cur = parseInt(range.value, 10) || 0;
      if (e.key === 'Home') {
        e.preventDefault();
        selectIndex(0);
      } else if (e.key === 'End') {
        e.preventDefault();
        selectIndex(state.labels.length - 1);
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        selectIndex(cur - 1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        selectIndex(cur + 1);
      }
    });

    renderTicks(state.labels.length - 1);
    selectIndex(state.labels.length - 1);

    return {
      updateSeries: function (labels, values) {
        state.labels = labels.slice();
        state.values = values.slice();
        if (!state.labels.length) {
          container.style.display = 'none';
          return;
        }
        container.style.display = '';
        renderTicks(state.labels.length - 1);
        selectIndex(state.labels.length - 1);
      },
      selectIndex: selectIndex
    };
  }

  function formatStrategicReport(container) {
    if (!container) return;
    var raw = container.getAttribute('data-raw-report') || container.textContent || '';
    raw = raw.trim();
    if (!raw) return;

    var lines = raw.replace(/\r\n/g, '\n').split('\n');
    var sections = [];
    var current = null;

    var headerRegex = /^(?:\d+\.\s+|#+\s*)(EXECUTIVE SUMMARY|KEY INSIGHTS|KEY DRIVERS|ACTIONABLE RECOMMENDATIONS|RECOMMENDED ACTIONS|30-DAY ACTION PLAN|[A-Z][A-Z0-9\s\-]{3,})$/i;

    lines.forEach(function (line) {
      var trimmed = line.trim();
      if (!trimmed) return;

      var hasHashPrefix = /^#{1,6}\s+/.test(trimmed);
      var cleanHeading = trimmed.replace(/^#{1,6}\s*/, '').replace(/\*\*/g, '').trim();
      var match = cleanHeading.match(/^(\d+\.\s+)?([A-Za-z0-9\s\-&':]+?)(?:\s*[:—-]\s*(.*))?$/);
      var isSectionHeader =
        hasHashPrefix ||
        headerRegex.test(cleanHeading) ||
        /^\d+\.\s+[A-Za-z\s]{4,}$/.test(cleanHeading) ||
        /^(Executive Summary|Key Insights|Key Drivers|Actionable Recommendations|Recommended Actions)\b/i.test(cleanHeading);

      if (isSectionHeader && match) {
        if (/^sustainability\s+analysis\s+report/i.test(cleanHeading)) return;
        var title = cleanHeading.replace(/^\d+\.\s*/, '').split(/[:—]/)[0].trim();
        var inlineRest = '';
        var sepIdx = cleanHeading.search(/[:—]/);
        if (sepIdx > -1 && cleanHeading.length - sepIdx > 3) {
          var after = cleanHeading.slice(sepIdx + 1).trim();
          if (after.length > 18) {
            title = cleanHeading.slice(0, sepIdx).replace(/^\d+\.\s*/, '').trim();
            inlineRest = after;
          }
        }
        current = { title: title, items: [], paragraphs: [] };
        sections.push(current);
        if (inlineRest) current.paragraphs.push(inlineRest);
        return;
      }

      if (!current) {
        current = { title: 'Executive Overview', items: [], paragraphs: [] };
        sections.push(current);
      }

      if (/^[-*•]\s+/.test(trimmed)) {
        current.items.push(trimmed.replace(/^[-*•]\s+/, ''));
      } else {
        current.paragraphs.push(trimmed);
      }
    });

    if (!sections.length) return;

    function escapeHtml(s) {
      return s
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    }

    function formatInline(s) {
      return escapeHtml(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    }

    container.className = 'report-grid';
    container.innerHTML = '';
    sections.forEach(function (sec) {
      var col = document.createElement('div');
      col.className = 'report-col';

      var h = document.createElement('div');
      h.className = 'report-heading';
      h.textContent = sec.title;
      col.appendChild(h);

      sec.paragraphs.forEach(function (pText) {
        var p = document.createElement('p');
        p.className = 'report-para';
        p.innerHTML = formatInline(pText);
        col.appendChild(p);
      });

      if (sec.items.length) {
        var ul = document.createElement('ul');
        ul.className = 'report-list';
        sec.items.forEach(function (item) {
          var li = document.createElement('li');
          li.innerHTML = formatInline(item);
          ul.appendChild(li);
        });
        col.appendChild(ul);
      }

      container.appendChild(col);
    });
  }

  window.EcoTrack = {
    attachChartScrubber: attachChartScrubber,
    formatStrategicReport: formatStrategicReport
  };

  document.addEventListener('DOMContentLoaded', function () {
    initScrollScrub();
    initReveals();
    document.querySelectorAll('[data-format-report]').forEach(formatStrategicReport);
  });
})();
