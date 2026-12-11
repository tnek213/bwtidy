// The Usage charts draw the numbers that the start page already provides in tables.
(function () {
  "use strict";
  var box = document.getElementById("usage-chart");
  if (!box || typeof uPlot === "undefined" || !window.fetch) {
    return;
  }
  var DAY = 86400;

  function color(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function dayLabel(t) {
    var date = new Date(t * 1000);
    return date.getUTCMonth() + 1 + "/" + date.getUTCDate();
  }

  // every UTC day of the chart, today included, null where no sample was taken, so no bar
  function series(demo) {
    var end = Math.floor(Date.now() / 1000 / DAY) * DAY;
    var start = end - (demo.chart_days - 1) * DAY;
    var byDay = {};
    demo.days.forEach(function (day) {
      byDay[Date.parse(day.day + "T00:00:00Z") / 1000] = day;
    });
    var x = [];
    var active = [];
    var capacity = [];
    var away = [];
    var days = [];
    var sampled = [];
    var known = null;
    for (var t = start; t <= end; t += DAY) {
      var day = byDay[t];
      x.push(t);
      active.push(day ? day.active : null);
      if (day) {
        known = day.capacity;
      }
      capacity.push(known);
      // a marker on the capacity line on each day with a visitor turned away
      var turned = day ? day.turned_away_no_vault + day.turned_away_full : 0;
      away.push(turned > 0 ? day.capacity : null);
      days.push(day || null);
      sampled.push(Boolean(day));
    }
    // the days before the first sample take its capacity, so the line runs across the chart
    var first = capacity.find(function (value) {
      return value != null;
    });
    for (var i = 0; first != null && capacity[i] == null; i++) {
      capacity[i] = first;
    }
    return {
      data: [x, active, capacity, away],
      days: days,
      sampled: sampled,
      start: start,
      end: end,
    };
  }

  function base(width) {
    var muted = color("--muted");
    var line = color("--line");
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
    };
  }

  function options(width, found) {
    var opts = base(width);
    var muted = color("--muted");
    var activeColor = color("--chart-active");
    var awayColor = color("--chart-away");
    // half a day of room on each side, so the first and the last bar show whole
    opts.scales.x = { time: true, range: [found.start - DAY / 2, found.end + DAY / 2] };
    opts.axes[0] = Object.assign({}, opts.axes[0], {
      incrs: [DAY, 2 * DAY, 3 * DAY, 7 * DAY, 14 * DAY],
      space: 40,
      values: function (u, ticks) {
        return ticks.map(dayLabel);
      },
    });
    function sampledValue(u, v, seriesIndex, index) {
      return index == null || !found.sampled[index] || v == null ? "" : String(v);
    }
    opts.series = [
      {
        label: "Day (UTC)",
        value: function (u, v) {
          return v == null ? "" : new Date(v * 1000).toISOString().slice(0, 10);
        },
      },
      {
        label: "Most at once",
        stroke: activeColor,
        fill: activeColor,
        width: 0,
        paths: uPlot.paths.bars({ size: [0.6, 32] }),
        points: { show: false },
        value: sampledValue,
      },
      {
        label: "Capacity",
        stroke: muted,
        width: 1.5,
        dash: [6, 4],
        points: { show: false },
        value: sampledValue,
      },
      {
        label: "Turned away",
        stroke: awayColor,
        width: 0,
        paths: function () {
          return null;
        },
        points: { show: true, size: 9, fill: awayColor, stroke: awayColor },
        value: function (u, v, seriesIndex, index) {
          var day = index == null ? null : found.days[index];
          if (!day) {
            return "";
          }
          var total = day.turned_away_no_vault + day.turned_away_full;
          if (!total) {
            return "0";
          }
          var split = day.turned_away_no_vault + " no vault ready, " + day.turned_away_full + " full";
          return total + " (" + split + ")";
        },
      },
    ];
    return opts;
  }

  function trafficOptions(width, weeks) {
    var opts = base(width);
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
          return options(width, found);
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
