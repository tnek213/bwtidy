// The Usage charts draw the numbers that the start page already provides in tables.
(function () {
  "use strict";
  var box = document.getElementById("usage-chart");
  if (!box || typeof uPlot === "undefined" || !window.fetch) {
    return;
  }
  var HOUR = 3600;

  function color(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  // every hour of the chart's days, null where no sample was taken, so a gap stays a gap
  function series(demo) {
    var end = Math.floor(Date.now() / 1000 / HOUR) * HOUR;
    var start = end - demo.chart_days * 24 * HOUR;
    var byHour = {};
    demo.hours.forEach(function (hour) {
      byHour[Date.parse(hour.hour) / 1000] = hour;
    });
    var x = [];
    var active = [];
    var capacity = [];
    var away = [];
    var counts = [];
    for (var t = start; t <= end; t += HOUR) {
      var hour = byHour[t];
      x.push(t);
      active.push(hour ? hour.active : null);
      capacity.push(hour ? hour.capacity : null);
      // a marker on the capacity line in each hour with a visitor turned away
      away.push(hour && hour.turned_away > 0 ? hour.capacity : null);
      counts.push(hour ? hour.turned_away : null);
    }
    return { data: [x, active, capacity, away], counts: counts };
  }

  function options(width, counts) {
    var muted = color("--muted");
    var line = color("--line");
    var awayColor = color("--chart-away");
    var axis = {
      stroke: muted,
      grid: { stroke: line, width: 1 },
      ticks: { stroke: line, width: 1 },
    };
    return {
      width: width,
      height: 240,
      tzDate: function (ts) {
        return uPlot.tzDate(new Date(ts * 1000), "Etc/UTC");
      },
      scales: {
        y: {
          range: function (u, min, max) {
            return [0, Math.max(1, max) + 1];
          },
        },
      },
      axes: [
        axis,
        Object.assign({}, axis, {
          incrs: [1, 2, 5, 10, 20, 50, 100],
          values: function (u, ticks) {
            return ticks.map(function (tick) {
              return String(tick);
            });
          },
        }),
      ],
      series: [
        {
          label: "Hour (UTC)",
          value: function (u, v) {
            return v == null
              ? ""
              : new Date(v * 1000).toISOString().slice(0, 16).replace("T", " ");
          },
        },
        { label: "Active sessions", stroke: color("--chart-active"), width: 2 },
        { label: "Capacity", stroke: muted, width: 1.5, dash: [6, 4] },
        {
          label: "Turned away",
          stroke: awayColor,
          width: 0,
          paths: function () {
            return null;
          },
          points: { show: true, size: 9, fill: awayColor, stroke: awayColor },
          value: function (u, v, seriesIndex, index) {
            return index == null || counts[index] == null ? "" : String(counts[index]);
          },
        },
      ],
    };
  }

  function trafficOptions(width, weeks) {
    var opts = options(width, []);
    function bar(label, name, align) {
      var fill = color(name);
      return {
        label: label,
        stroke: fill,
        fill: fill,
        width: 0,
        paths: uPlot.paths.bars({ align: align, size: [0.35, 24] }),
        points: { show: false },
      };
    }
    opts.scales.x = { time: false, range: [-0.5, weeks.length - 0.5] };
    opts.axes[0] = Object.assign({}, opts.axes[0], {
      incrs: [1, 2, 4, 8, 13, 26, 52, 104, 208, 416],
      space: 85,
      values: function (u, ticks) {
        return ticks.map(function (tick) {
          return weeks[tick] ? weeks[tick].week : "";
        });
      },
    });
    opts.axes[1].incrs = opts.axes[1].incrs.concat([200, 500, 1000, 2000, 5000, 10000]);
    opts.series = [
      {
        label: "Week (UTC)",
        value: function (u, index) {
          return index == null ? "" : "Week of " + weeks[index].week;
        },
      },
      bar("Start page views", "--chart-active", -1),
      bar("Demos started", "--chart-away", 1),
    ];
    return opts;
  }

  function draw(target, data, chartOptions, details) {
    var plot = null;
    var width = 0;
    function render() {
      width = target.clientWidth;
      if (!width) {
        return;
      }
      if (plot) {
        plot.destroy();
      }
      plot = new uPlot(chartOptions(width), data, target);
    }
    function fit() {
      if (target.clientWidth !== width) {
        render();
      }
    }
    target.hidden = false;
    render();
    window.addEventListener("resize", fit);
    if (details) {
      details.addEventListener("toggle", fit);
    }
    if (window.matchMedia) {
      var dark = window.matchMedia("(prefers-color-scheme: dark)");
      if (dark.addEventListener) {
        dark.addEventListener("change", render);
      }
    }
  }

  fetch(box.getAttribute("data-src"), { credentials: "same-origin" })
    .then(function (response) {
      return response.ok ? response.json() : null;
    })
    .then(function (usage) {
      if (usage && usage.demo) {
        var found = series(usage.demo);
        draw(box, found.data, function (width) {
          return options(width, found.counts);
        });
        var weeks = usage.demo.traffic.weeks;
        var traffic = document.getElementById("traffic-chart");
        if (traffic && weeks.length) {
          var data = [
            weeks.map(function (week, index) { return index; }),
            weeks.map(function (week) { return week.views; }),
            weeks.map(function (week) { return week.starts; }),
          ];
          draw(traffic, data, function (width) {
            return trafficOptions(width, weeks);
          }, document.getElementById("usage-extra"));
        }
      }
    })
    .catch(function () {});
})();
