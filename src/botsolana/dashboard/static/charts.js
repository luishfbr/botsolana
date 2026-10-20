// Desenha os gráficos do painel a partir dos blocos JSON da página (sem script inline).
// Roda ao carregar a página e depois de cada atualização do HTMX.
(function () {
  "use strict";

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function render(canvas) {
    var source = document.getElementById(canvas.dataset.source);
    if (!source || typeof Chart === "undefined") {
      return;
    }
    var data = JSON.parse(source.textContent);
    var palette = [cssVar("--accent"), cssVar("--series-2")];
    var existing = Chart.getChart(canvas);
    if (existing) {
      existing.destroy();
    }
    new Chart(canvas, {
      type: canvas.dataset.chart,
      data: {
        labels: data.labels,
        datasets: data.series.map(function (serie, index) {
          var color = palette[index % palette.length];
          return {
            label: serie.label,
            data: serie.data.map(Number),
            backgroundColor: color,
            borderColor: color,
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.2
          };
        })
      },
      options: {
        animation: false,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: cssVar("--muted") } } },
        scales: {
          x: { ticks: { color: cssVar("--muted"), maxTicksLimit: 12 }, grid: { display: false } },
          y: { ticks: { color: cssVar("--muted") }, grid: { color: cssVar("--border") } }
        }
      }
    });
  }

  function renderAll(root) {
    root.querySelectorAll("canvas[data-chart]").forEach(render);
  }

  document.addEventListener("DOMContentLoaded", function () {
    renderAll(document);
  });
  document.addEventListener("htmx:afterSwap", function (event) {
    renderAll(event.detail.elt);
  });
})();
