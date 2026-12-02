/* Interactive comparison views. All figure data is prepared locally by Python. */
(() => {
  "use strict";
  const palette = ["#21685c", "#b05830"];
  const plotOptions = {responsive: false, displaylogo: false, scrollZoom: false,
    modeBarButtons: [["zoom2d", "pan2d", "resetScale2d", "toImage"]]};
  const chartDisposers = new WeakMap();
  const unavailable = [null, 0];
  const number = new Intl.NumberFormat("en-US", {maximumFractionDigits: 2});

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function button(text, action) {
    const node = element("button", text);
    node.type = "button";
    node.onclick = action;
    return node;
  }
  function selectField(title, items, value, change) {
    const wrapper = element("label", null, "nv-field");
    const input = document.createElement("select");
    input.setAttribute("aria-label",title);
    for (const [key, text] of items) {
      const option = element("option", text);
      option.value = key;
      input.append(option);
    }
    input.value = value;
    input.addEventListener("change", () => change(input.value));
    wrapper.append(element("span", title), input);
    return wrapper;
  }
  function box(title, note) {
    const panel = element("section", null, "nv-panel");
    panel.append(element("h3", title));
    if (note) panel.append(element("p", note, "nv-note"));
    return panel;
  }
  function disclosure(label) {
    const node = element("details", null, "nv-detail");
    node.append(element("summary", label));
    return node;
  }
  function display(cell, suffix = "") {
    const value = cell?.[0];
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    let formatted = value !== 0 && Math.abs(value) < 0.01 ? value.toPrecision(2) : number.format(value);
    // Reserve the exact rubric maximums for full credit, including in averages.
    const whole = Math.round(value);
    if (value !== whole && (Math.abs(whole) === 25 || Math.abs(whole) === 100) && formatted === String(whole)) {
      const places = Math.ceil(-Math.log10(Math.abs(value - whole))) + 1;
      formatted = String(Number(value.toFixed(Math.min(15, places))));
    }
    return formatted + (suffix === "%" ? "%" : suffix ? " " + suffix : "");
  }
  function cellText(cell, entity, suffix = "") {
    const value = display(cell, suffix);
    return entity.kind === "average" ? value + " [" + (cell?.[1] ?? 0) + "/" + entity.runs + "]" : value;
  }
  function difference(a, b, unit) {
    if (!a?.[1] || !b?.[1]) return "—";
    const change = b[0] - a[0];
    return (change > 0 ? "+" : "") + display([change, 1], unit === "%" ? "pp" : unit);
  }
  function table(headings, rows) {
    const wrapper = element("div", null, "nv-scroll");
    const node = element("table", null, "nv-table");
    const head = node.createTHead().insertRow();
    headings.forEach(text => {
      const th = element("th", text); th.scope = "col"; head.append(th);
    });
    const body = node.createTBody();
    rows.forEach(cells => {
      const row = body.insertRow();
      cells.forEach(text => {row.insertCell().textContent = text;});
    });
    wrapper.append(node);
    return wrapper;
  }
  function pagedRows(parent, headings, rows, name) {
    const filter = element("input");
    filter.type = "search"; filter.placeholder = "Filter " + name;
    filter.setAttribute("aria-label", filter.placeholder);
    const stage = element("div");
    const nav = element("div", null, "nv-pages");
    let page = 0, matches = rows;
    function redraw() {
      const pages = Math.max(1, Math.ceil(matches.length / 25));
      page = Math.max(0, Math.min(page, pages - 1));
      const start = page * 25;
      const previous = button("Previous", () => {page--; redraw();});
      const next = button("Next", () => {page++; redraw();});
      previous.disabled = !page; next.disabled = page + 1 === pages;
      const caption = matches.length
        ? (start + 1) + "–" + Math.min(start + 25, matches.length) + " of " + number.format(matches.length)
        : "0 results";
      stage.replaceChildren(table(headings, matches.slice(start, start + 25)));
      nav.replaceChildren(previous, element("span", caption), next);
    }
    filter.addEventListener("input", () => {
      const query = filter.value.trim().toLowerCase();
      matches = query ? rows.filter(row => String(row[0]).toLowerCase().includes(query)) : rows;
      page = 0; redraw();
    });
    parent.append(filter, stage, nav); redraw();
  }
  function escapePlot(value) {
    return String(value).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  }
  function removePlots(root) {
    for (const node of root.querySelectorAll(".nv-figure")) chartDisposers.get(node)?.();
  }
  function plot(parent, layout, series, config = {}) {
    if (!window.Plotly) {
      parent.append(element("p", "Chart unavailable. The results tables contain the values.", "nv-note"));
      return;
    }
    const frame = element("div", null, "nv-figure");
    const chart = element("div", null, "nv-plot");
    chart.setAttribute("role", "group");
    chart.setAttribute("aria-label", parent.closest(".nv-panel")?.querySelector("h3")?.textContent || "Chart");
    frame.append(chart);
    parent.append(frame);
    let lastWidth = 0, scheduled = 0, drawing = false, disposed = false;
    const observer = new ResizeObserver(schedule);
    chartDisposers.set(frame, dispose);

    // HTML lets long participant names wrap without taking space from the axes.
    if (layout.showlegend !== false && series.length > 1) {
      const legend = element("div", null, "nv-legend");
      series.forEach((trace, index) => {
        const label = String(trace.name).replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&amp;/g,"&");
        const key = button(label, () => {
          if (!chart.data || disposed) return;
          const visible = key.getAttribute("aria-pressed") !== "true";
          key.setAttribute("aria-pressed", String(visible));
          window.Plotly.restyle(chart, {visible:visible ? true : "legendonly"}, [index]);
        });
        const swatch = element("span", null, trace.line ? "nv-line" : "nv-bar");
        swatch.style.setProperty("--series", trace.line?.color || trace.marker?.color || colors(index));
        if (trace.line?.dash === "dash") swatch.classList.add("nv-dashed");
        key.prepend(swatch);
        key.title = "Show or hide " + label;
        key.setAttribute("aria-pressed", "true");
        legend.append(key);
      });
      frame.append(legend);
    }

    function dispose() {
      if (disposed) return;
      disposed = true;
      observer.disconnect();
      cancelAnimationFrame(scheduled);
      if (!drawing && chart._fullLayout) window.Plotly.purge(chart);
      chartDisposers.delete(frame);
    }
    function schedule() {
      if (!disposed && !drawing && !scheduled) scheduled = requestAnimationFrame(draw);
    }
    async function draw() {
      scheduled = 0;
      const width = frame.clientWidth;
      if (disposed || !width || width === lastWidth) return;
      drawing = true;
      const overrides = {
        width, height:config.height ?? (width < 430 ? 280 : 305),
        "margin.l":width < 430 ? 46 : 58, "margin.r":width < 430 ? 10 : 18,
        "margin.t":12, "margin.b":48, ...config.onWidth?.(width)
      };
      try {
        if (lastWidth) {
          await window.Plotly.relayout(chart, overrides);
        } else {
          const initial = structuredClone(layout);
          initial.autosize = false;
          initial.showlegend = false;
          for (const [path, value] of Object.entries(overrides)) {
            const steps = path.split(".");
            const property = steps.pop();
            let target = initial;
            for (const step of steps) target = target[step] ??= {};
            target[property] = value;
          }
          await window.Plotly.newPlot(chart, series, initial, plotOptions);
        }
        lastWidth = width;
      } catch {
        if (!disposed) {
          dispose();
          frame.replaceChildren(element("p", "Chart unavailable. The results tables contain the values.", "nv-note"));
        }
      } finally {
        drawing = false;
        if (disposed && chart._fullLayout) window.Plotly.purge(chart);
        else if (frame.clientWidth !== width) schedule();
      }
    }
    observer.observe(frame);
    schedule();
  }
  function knownKeys(first, second, field) {
    return [...new Set([...Object.keys(first[field]), ...Object.keys(second?.[field] || {})])];
  }
  function colors(index) {return palette[index % palette.length];}
  function inspection(panel, people, keys, title, callback, suffix = "") {
    if (!panel.open) {
      panel.addEventListener("toggle", () => {
        if (panel.open) inspection(panel, people, keys, title, callback, suffix);
      }, {once:true});
      return;
    }
    const [a, b] = people;
    const headings = [title, ...people.map(p => p.label)];
    if (b) headings.push("Second − first");
    const values = keys.map(key => {
      const [label, acell] = callback(a, key);
      const row = [label, cellText(acell, a, suffix)];
      if (b) {
        const bcell = callback(b, key)[1];
        row.push(cellText(bcell, b, suffix), difference(acell, bcell, suffix));
      }
      return row;
    });
    pagedRows(panel, headings, values, title.toLowerCase());
  }
  function chartNames(people) {
    const counts = new Map();
    for (const p of people) counts.set(p.label, (counts.get(p.label) || 0) + 1);
    return people.map(p => counts.get(p.label) > 1 ? p.label + " (" + p.id + ")" : p.label);
  }
  function makeTraces(people, keys, field, label, horizontal = false, unit = "") {
    const names = chartNames(people);
    const labels = keys.map(key => escapePlot(label(key)));
    return people.map((person, index) => {
      const cells = keys.map(key => person[field][key] || unavailable);
      const values = cells.map(cell => cell[1] ? cell[0] : null);
      return {
        type:"bar", orientation:horizontal ? "h" : "v", name:escapePlot(names[index]),
        marker:{color:colors(index)}, x:horizontal ? values : labels, y:horizontal ? labels : values,
        customdata:cells.map((cell,i) => [labels[i], display(cell,unit), cell[1], person.runs]),
        hovertemplate:"%{customdata[0]}<br>%{customdata[1]}<br>%{customdata[2]} of %{customdata[3]} contributing<extra>%{fullData.name}</extra>"
      };
    });
  }
  function installStyle() {
    if (document.getElementById("nv-dashboard-style")) return;
    const style = element("style");
    style.id = "nv-dashboard-style";
    style.textContent = [
      ".nv-dashboard{display:grid;grid-template-columns:minmax(0,1fr);gap:1.2rem;color:#203c3b;min-width:0;line-height:1.5}",
      ".nv-dashboard h2,.nv-dashboard h3,.nv-dashboard h4{color:#183936;letter-spacing:-.02em;margin:0 0 .35rem;text-transform:none}",
      ".nv-dashboard h3{font-size:1.18rem}.nv-dashboard h4{font-size:1rem}.nv-dashboard p{margin:.3rem 0 .8rem}",
      ".nv-dashboard .nv-note,.nv-dashboard .nv-pages{color:#495f5c;font-size:.91rem}",
      ".nv-panel{border:1px solid #cfddda;border-radius:12px;background:#fff;padding:clamp(.8rem,2vw,1.35rem);min-width:0}",
      ".nv-rows,.nv-body{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem;min-width:0}.nv-grid,.nv-findings{display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}",
      ".nv-controls,.nv-pages{display:flex;gap:.7rem;align-items:end;flex-wrap:wrap}.nv-pages{align-items:center;margin:.4rem 0}",
      ".nv-dashboard label.nv-field{flex:1 1 200px;min-width:0;max-width:32rem;margin:0}.nv-field span{display:block;font-size:.88rem;font-weight:600}",
      ".nv-dashboard select,.nv-dashboard input{box-sizing:border-box;max-width:100%;background:white;color:#203c3b;border:1px solid #a0b5af;border-radius:6px;padding:.45rem .6rem;font:inherit}",
      ".nv-dashboard .nv-field select{width:100%}.nv-dashboard input[type=search]{width:19rem;margin:.25rem 0}",
      ".nv-dashboard button{font:inherit;padding:.4rem .7rem;color:#154e46;border:1px solid #8da9a2;background:#f5faf8;border-radius:6px;cursor:pointer}",
      ".nv-dashboard button:disabled{opacity:.45;cursor:default}.nv-dashboard .nv-scroll{max-width:100%;overflow:auto}",
      ".nv-dashboard .nv-table{border-collapse:collapse;width:100%;font-size:.9rem;font-variant-numeric:tabular-nums;margin:.4rem 0 .7rem}",
      ".nv-dashboard .nv-table td,.nv-dashboard .nv-table th{padding:.5rem .7rem;text-align:left;border-bottom:1px solid #dce5e2;white-space:nowrap}",
      ".nv-dashboard .nv-table th{background:#eff5f2;color:#294c45}.nv-dashboard .nv-detail{border-top:1px solid #d7e3df;margin-top:.8rem;padding-top:.6rem}",
      ".nv-dashboard summary{cursor:pointer;color:#18594f;font-weight:600}.nv-dashboard :is(h2,h3,h4,summary,.nv-note){overflow-wrap:anywhere}",
      ".nv-figure{min-width:0;width:100%;contain:inline-size}.nv-plot{min-width:0;width:100%}.nv-figure .modebar{max-width:100%}",
      ".nv-explorer-chart{display:grid;align-items:center;min-width:0}.nv-explorer-empty{text-align:center}",
      ".nv-legend{display:flex;flex-wrap:wrap;gap:.25rem .65rem;align-items:center;margin:.35rem 0}.nv-dashboard .nv-legend button{display:inline-flex;align-items:center;gap:.4rem;min-width:0;max-width:100%;border:0;background:transparent;padding:.15rem .25rem;color:#314d46;text-align:left;font-size:.85rem;overflow-wrap:anywhere}.nv-legend button[aria-pressed=false]{opacity:.55;text-decoration:line-through}",
      ".nv-line,.nv-bar{display:inline-block;flex:none}.nv-line{width:1.45rem;border-top:3px solid var(--series)}.nv-line.nv-dashed{border-top-style:dashed}.nv-bar{width:.72rem;height:.72rem;background:var(--series);border-radius:2px}",
      ".nv-findings{margin:.9rem 0}.nv-finding{min-width:0;border-left:3px solid var(--series);padding-left:.9rem}.nv-dashboard .nv-finding h4{margin:0 0 .55rem}.nv-finding dl{margin:0;display:grid;grid-template-columns:minmax(7.4rem,.8fr) minmax(0,1.5fr);gap:.35rem .65rem;align-items:baseline}.nv-finding dt{font-size:.86rem;color:#495f5c}.nv-finding dd{margin:0;font-weight:600;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.nv-finding small{display:block;color:#495f5c;font-size:.78rem;font-weight:400}.nv-finding details{font-size:.84rem;font-weight:400}",
      ".nv-dashboard pre{max-height:24rem;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6f5;color:#273d39;padding:.8rem;font-size:.86rem}",
      ".nv-dashboard .nv-alert{border-left:3px solid #b48335;padding:.35rem .7rem;background:#faf4e8}.nv-dashboard .nv-note strong{font-weight:650}"
    ].join("\n");
    document.head.append(style);
  }
  function participantDetails(parent, entity, raw) {
    if (!raw) return;
    const card = box(entity.label, raw.status || "");
    parent.append(card);
    if (raw.error) card.append(element("p", String(raw.error), "nv-alert"));
    const parts = raw.grade?.parts || {};
    const contents = disclosure("How the rubric score was calculated");
    Object.entries(parts).forEach(([key, mark]) => {
      if (!mark) return;
      const item = element("p");
      const labels = {total:"Total failures",hours:"Hourly counts",ips:"Source IP counts",evidence:"Leading-IP evidence"};
      item.append(element("strong", (labels[key] || key) + " · " + display([mark.points,1]) + " / 25"));
      if (mark.explanation) item.append(document.createTextNode(" — " + mark.explanation));
      if (Number.isFinite(mark.matched) && Number.isFinite(mark.denominator)) {
        item.append(document.createTextNode(" (" + mark.matched + " matched, " + mark.denominator + " compared)"));
      }
      contents.append(item);
    });
    if (!Object.keys(parts).length) contents.append(element("p","No grade was recorded."));
    for (const warning of raw.grade?.warnings || []) contents.append(element("p",warning,"nv-alert"));
    card.append(contents);
    for (const [title, text] of [["Methodology", raw.methodology], ["Python code", raw.code]]) {
      const d = disclosure(title); d.append(element("pre", text || "No file available.")); card.append(d);
    }
  }
  function evidence(parent, entity, output) {
    if (!output || !Array.isArray(output.leaders)) return;
    const section = disclosure(entity.label + " · leading IPs and original line numbers");
    parent.append(section);
    if (!output.leaders.length) {section.append(element("p","No leading IPs reported.")); return;}
    section.addEventListener("toggle", () => {
      if (!section.open || section.dataset.loaded) return;
      section.dataset.loaded = "yes";
      for (const lead of output.leaders) {
        if (!lead || typeof lead !== "object") continue;
        const rows = Array.isArray(lead.line_ids) ? lead.line_ids : [];
        const sub = disclosure(String(lead.ip) + " · " + rows.length + " submitted line IDs");
        sub.addEventListener("toggle", () => {
          if (!sub.open || sub.dataset.loaded) return;
          sub.dataset.loaded = "yes";
          pagedRows(sub, ["Original line number"], rows.map(v=>[String(v)]), "line numbers");
        });
        section.append(sub);
      }
    });
  }
  function hourProfile(parent, board, people) {
    const panel = box("Failed logins by hour", "Each point is a reported hour. Lines break where hours are missing. Hover over an hour to compare counts.");
    parent.append(panel);
    const keys = new Set(knownKeys(people[0], people[1], "hours"));
    const axis = board.hours.filter(([key]) => keys.has(key));
    if (axis.length) {
      const layout = structuredClone(board.layouts.hours);
      layout.hovermode = "x unified";
      layout.xaxis.title = {text:"Month-day and hour"};
      // Pick ticks by elapsed hours: a dense cluster should not get all the labels.
      function hourTicks(width) {
        const limit = Math.max(2, Math.min(9, Math.floor((width - 45) / 76)));
        const last = axis[axis.length - 1];
        const gap = (last[1] - axis[0][1]) / (limit - 1);
        const ticks = [axis[0]];
        for (const pair of axis.slice(1,-1)) {
          if (pair[1] - ticks[ticks.length - 1][1] >= gap && last[1] - pair[1] >= gap) ticks.push(pair);
        }
        if (axis.length > 1) ticks.push(last);
        return {"xaxis.tickmode":"array", "xaxis.tickvals":ticks.map(t=>t[1]),
          "xaxis.ticktext":ticks.map(t=>escapePlot(t[0]).replace(" ","<br>")), "xaxis.tickangle":0};
      }
      const names = chartNames(people);
      if (people.length === 2 && axis.every(([key]) => people[0].hours[key]?.[0] === people[1].hours[key]?.[0])) {
        panel.append(element("p", "Both entries report the same count for all "+number.format(axis.length)+
          " shown hours. The dashed line follows the solid line.", "nv-note"));
      }
      const traces = people.map((p, index) => {
        const x=[], y=[], customdata=[];
        let previous = null;
        for (const [key, slot] of axis) {
          if (previous !== null && slot - previous > 1) {
            x.push(previous + 1); y.push(null); customdata.push(["", 0, p.runs, "—"]);
          }
          const cell = p.hours[key] || unavailable;
          x.push(slot); y.push(cell[0]); customdata.push([key, cell[1], p.runs, display(cell)]);
          previous = slot;
        }
        // Leave dense lines visible while marking each run's ends and isolated observations.
        const dense = axis.length > 180;
        const stride = Math.ceil(axis.length / 24);
        const diameter = index ? 5 : 8;
        const sizes = dense ? y.map((value,i) => {
          if (value === null) return 0;
          const edge = y[i-1] == null || y[i+1] == null;
          return edge || i % stride === 0 ? diameter : 0;
        }) : diameter;
        return {type:"scatter", mode:"lines+markers",
          x,y,customdata,name:escapePlot(names[index]),connectgaps:false,
          line:{color:colors(index), dash:index ? "dash":"solid", width:index?2:3},
          marker:{color:colors(index),size:sizes,symbol:index ? "diamond" : "circle-open"},
          hovertemplate:"%{customdata[0]} · %{customdata[3]} failed logins<br>%{customdata[1]} of %{customdata[2]} contributing<extra>%{fullData.name}</extra>"};
      });
      plot(panel, layout, traces, {onWidth:hourTicks});
    } else panel.append(element("p", "No valid hourly observations."));
    const values = disclosure("All hourly counts");panel.append(values);
    const ordered = axis.map(x=>x[0]);
    const validKeys = new Set(ordered);
    const invalid = [...keys].filter(k=>!validKeys.has(k)).sort();
    inspection(values, people, [...ordered,...invalid], "Hour", (p,k)=>[k,p.hours[k]]);
  }
  function ipProfile(parent, board, people) {
    const panel = box("Source IP comparison", "The chart shows up to ten addresses, ranked by the larger count across the current selection. The table includes every reported address.");
    parent.append(panel);
    const keys = knownKeys(people[0], people[1], "ips");
    function largest(k) {return Math.max(...people.map(p=>p.ips[k]?.[0] ?? -1));}
    keys.sort((a,b)=>largest(b)-largest(a) || a.localeCompare(b));
    if (keys.length) {
      const top = keys.slice(0,10);
      const layout = structuredClone(board.layouts.ips);
      layout.xaxis = {...layout.yaxis, type:"linear", title:{text:"Failed logins"}, rangemode:"tozero"};
      layout.yaxis = {...board.layouts.ips.xaxis, title:{text:""}, type:"category", autorange:"reversed",
        categoryorder:"array", categoryarray:top.map(escapePlot), tickmode:"array", tickvals:top.map(escapePlot)};
      layout.bargap = 0.26;
      const longAddresses = top.some(address => address.length > 18);
      plot(panel, layout, makeTraces(people, top, "ips", k=>k, true, "failed logins"), {
        height:Math.max(335, 150 + top.length * (longAddresses ? 54 : 34)),
        onWidth(width) {
          const chars = width < 560 ? 16 : 40;
          return {"yaxis.ticktext":top.map(address=>(address.match(new RegExp(".{1,"+chars+"}","gu")) || [address]).map(escapePlot).join("<br>"))};
        }
      });
    } else panel.append(element("p", "No source IP counts available."));
    const values=disclosure("All source IP counts");panel.append(values);
    inspection(values, people, keys, "IP address", (p,k)=>[k,p.ips[k]]);
  }
  function compareCounts(first, second, field, noun) {
    const keys=knownKeys(first,second,field);
    if (!keys.length) return null;
    let matched=0, both=0, largest=0, where="";
    for (const k of keys) {
      const a=first[field][k], b=second[field][k];
      if (!a?.[1] || !b?.[1]) continue;
      both++;
      const gap=Math.abs(a[0]-b[0]);
      if (gap===0) matched++;
      if (gap>largest) {largest=gap;where=k;}
    }
    let observation=first.label + " and " + second.label + " reported the same count for " + matched + " of " + keys.length + " distinct " + noun + ".";
    if (both!==keys.length) observation+=" Both supplied values for " + both + ".";
    if (largest) observation+=" The largest difference where both supplied a value was " + display([largest,1]) + " at " + where + ".";
    return observation;
  }
  function metricExplorer(parent, board, entries) {
    const panel=box("Explore two measures","Each point shows a combination of the two measures. A purple square marks entries with identical values. Hover over a point to see who contributed.");
    parent.append(panel);
    const controls=element("div",null,"nv-controls");
    const chartArea=element("div",null,"nv-explorer-chart");
    const chartHeight=305;
    chartArea.style.minHeight=chartHeight+"px";
    const caption=element("p",null,"nv-note");
    const values=element("div");
    panel.append(controls,chartArea,caption,values);
    const items=Object.entries(board.metrics).map(([key,[title]])=>[key,title]);
    const names = chartNames(entries);
    let column="work", row="score";
    // Keep the active select mounted while its chart and table change.
    controls.append(
      selectField("Horizontal measure",items,column,k=>{column=k;draw();}),
      selectField("Vertical measure",items,row,k=>{row=k;draw();})
    );
    function axisLabel(key) {
      const [name,unit]=board.metrics[key];return unit?name+" ("+unit+")":name;
    }
    function draw() {
      removePlots(chartArea);
      chartArea.replaceChildren();
      const groups = new Map();
      let available = 0;
      entries.forEach((p,i) => {
        if (!p.stats[column][1] || !p.stats[row][1]) return;
        available++;
        const x = p.stats[column][0], y = p.stats[row][0];
        const key = JSON.stringify([x,y]);
        if (!groups.has(key)) groups.set(key,{x,y,kind:p.kind,names:[]});
        groups.get(key).names.push(names[i]);
      });
      if (available) {
        const layout=structuredClone(board.layouts.relationship);
        layout.xaxis.title={text:axisLabel(column)};layout.yaxis.title={text:axisLabel(row)};
        layout.showlegend=false;
        const points = [...groups.values()];
        const series = {type:"scatter", mode:"markers", x:points.map(p=>p.x), y:points.map(p=>p.y),
          marker:{
            size:points.map(p=>p.names.length>1 ? Math.min(24,12+2*Math.log2(p.names.length)) : 10),
            symbol:points.map(p=>p.names.length>1 ? "square" : p.kind==="average" ? "diamond" : "circle"),
            color:points.map(p=>p.names.length>1 ? "#62478b" : p.kind==="ai" ? "#247767" : p.kind==="average" ? "#a56522" : "#365c8c")
          },
          customdata:points.map(p=>[p.names.slice(0,4).map(escapePlot).join("<br>")+
            (p.names.length>4?"<br>+"+(p.names.length-4)+" more":""),
            display([p.x,1],board.metrics[column][1]),display([p.y,1],board.metrics[row][1])]),
          hovertemplate:"%{customdata[0]}<br>"+escapePlot(board.metrics[column][0])+": %{customdata[1]}<br>"+
            escapePlot(board.metrics[row][0])+": %{customdata[2]}<extra></extra>"
        };
        plot(chartArea,layout,[series],{height:chartHeight});
      } else {
        chartArea.append(element("p","No entries have values for both selected measures.","nv-note nv-explorer-empty"));
      }
      caption.textContent=available+" of "+entries.length+" entries have values on both axes.";
      const headings=["Entry",axisLabel(column),axisLabel(row)];
      const rows=entries.map((p,i)=>[names[i],cellText(p.stats[column],p,board.metrics[column][1]),
        cellText(p.stats[row],p,board.metrics[row][1])]);
      if (rows.length > 25) {
        const page=element("div");
        pagedRows(page,headings,rows,"entries");
        values.replaceChildren(page);
      } else values.replaceChildren(table(headings,rows));
    }
    draw();
  }
  function rosterChart(parent, board, entries) {
    const controls=element("div",null,"nv-controls"), chart=element("div");
    parent.append(controls,chart);
    let metric="score", page=0;
    const pageSize=12;
    const names=chartNames(entries);
    const choices=Object.entries(board.metrics).map(([key,[label]])=>[key,label]);
    function draw() {
      controls.replaceChildren(selectField("Measure by participant",choices,metric,key=>{metric=key;page=0;draw();}));
      removePlots(chart);chart.replaceChildren();
      const layout=structuredClone(board.overview.layout);
      const original=board.overview.data[0];
      const [title,unit]=board.metrics[metric];
      const values=entries.map(p=>p.stats[metric] || unavailable);
      if (!values.some(cell=>cell?.[1])) {
        chart.append(element("p","No " + title.toLowerCase() + " values were reported.","nv-note"));return;
      }
      const start=page*pageSize, stop=Math.min(start+pageSize,entries.length);
      if (entries.length>pageSize) {
        const prev=button("Previous entries",()=>{page--;draw();});
        const next=button("Next entries",()=>{page++;draw();});
        prev.disabled=start===0;next.disabled=stop===entries.length;
        controls.append(prev,element("span",(start+1)+"–"+stop+" of "+entries.length),next);
      }
      // Keep each run's numeric slot even when its label or value matches another.
      const slots=original.x.slice(start,stop);
      const selected=values.slice(start,stop);
      const maximum=values.reduce((max,cell)=>cell[1]?Math.max(max,cell[0]):max,0);
      layout.xaxis={...layout.yaxis,type:"linear",title:{text:title+(unit?" ("+unit+")":"")},
        range:[0,unit==="%"?Math.max(100,maximum)*1.04:(maximum||1)*1.07]};
      layout.yaxis={...board.overview.layout.xaxis,type:"linear",title:{text:""},showgrid:false,
        tickmode:"array",tickvals:slots,range:[slots[slots.length-1]+0.55,slots[0]-0.55]};
      layout.annotations=[];
      selected.forEach((cell,i)=>{
        if (!cell[1] || cell[0]===0) layout.annotations.push({x:0,y:slots[i],xref:"x",yref:"y",
          text:cell[1]?display(cell,unit):"Missing",showarrow:false,xanchor:"left",xshift:4,font:{color:"#495f5c",size:11}});
      });
      const trace={...original,orientation:"h",y:slots,x:selected.map(c=>c[1]?c[0]:null),
        marker:{...original.marker,color:original.marker.color.slice(start,stop)},
        customdata:selected.map((c,i)=>[escapePlot(names[start+i]),display(c,unit),c[1],entries[start+i].runs]),
        hovertemplate:"%{customdata[0]}<br>"+escapePlot(title)+": %{customdata[1]}<br>%{customdata[2]} of %{customdata[3]} contributing<extra></extra>"};
      plot(chart,layout,[trace],{height:Math.max(300,140+slots.length*40),onWidth(width){
        const cap=width < 480 ? 15 : 32;
        return {"yaxis.ticktext":names.slice(start,stop).map((name,i)=>name.length<=cap?escapePlot(name):
          escapePlot(name.slice(0,cap-1))+"…<br>"+escapePlot(entries[start+i].id))};
      }});
    }
    draw();
  }
  function findingsFor(person, color, showName, warnings) {
    const section = element("section", null, "nv-finding");
    section.style.setProperty("--series", color);
    if (showName) section.append(element("h4", person.label));
    const list = element("dl");
    function row(title, value, detail, ties) {
      const data = element("dd", value);
      if (detail) data.append(element("small", detail));
      if (ties?.length > 3) {
        const group = disclosure("See all " + number.format(ties.length) + " tied entries");
        group.addEventListener("toggle", () => {
          if (group.open) pagedRows(group, ["Tied entry"], ties.map(key => [key]), "ties");
        }, {once:true});
        data.append(group);
      }
      list.append(element("dt", title), data);
    }
    row("Reported failed logins", cellText(person.stats.failures, person));
    if (person.kind !== "reference") {
      row("Rubric score", cellText(person.stats.score, person, "%"));
      row("Time spent solving", cellText(person.stats.work, person, "s"));
    }
    for (const item of person.findings || []) row(item.title, item.value, item.detail, item.ties);
    section.append(list);
    if (warnings?.length) {
      const details = disclosure("Grading warnings (" + warnings.length + ")");
      for (const message of warnings) details.append(element("p", message, "nv-alert"));
      section.append(details);
    }
    return section;
  }
  function renderPair(stage, board, people, rawById, reference) {
    removePlots(stage); stage.replaceChildren();
    const [first, second] = people;
    const title = second ? first.label + " versus " + second.label : first.label;
    const panel = box(title);
    stage.append(panel);
    const findings = element("div", null, "nv-findings");
    people.forEach((person, index) => findings.append(findingsFor(
      person, colors(index), !!second, rawById.get(person.id)?.grade?.warnings
    )));
    panel.append(findings);
    const hasMean = people.some(p=>p.kind==="average");
    if (hasMean) {
      const own = people.find(p=>p.kind==="ai");
      const count = people.find(p=>p.kind==="average").runs;
      panel.append(element("p", "The AI average includes " + count + " AI run" + (count===1?"":"s") + ". Brackets show contributors / runs for each value." + (own ? " " + own.label + " is included in this average." : ""), "nv-note"));
    }
    const rows = Object.entries(board.metrics).map(([key,[label,unit]])=>{
      const values=[label, ...people.map(p=>cellText(p.stats[key],p,unit))];
      if (second) values.push(difference(first.stats[key], second.stats[key], unit));
      return values;
    });
    const allMeasures = disclosure(second ? "All measures and differences" : "All measures");
    allMeasures.append(table(["Measure",...people.map(p=>p.label),...(second?["Second − first"]:[])],rows));
    panel.append(allMeasures);
    const timingNotes = [];
    if (people.some(p => p.kind === "human")) timingNotes.push("Human solving time is entered manually.");
    if (people.some(p => ["ai", "average", "simulated"].includes(p.kind))) timingNotes.push("Each AI reports its own solving time.");
    timingNotes.push("Unknown times are excluded from time averages. A dash means unavailable. Percentage differences use percentage points (pp).");
    allMeasures.append(element("p", timingNotes.join(" "), "nv-note"));
    if (second) {
      for (const [field,noun] of [["hours","hours"],["ips","source IPs"]]) {
        const observation=compareCounts(first,second,field,noun);
        if (observation) panel.append(element("p",observation,"nv-note"));
      }
    }
    const profiles = element("div",null,"nv-grid");stage.append(profiles);
    hourProfile(profiles,board,people);
    ipProfile(profiles,board,people);
    const grid = element("div",null,"nv-grid");stage.append(grid);
    if (people.some(p=>p.kind!=="reference")) {
      const marks = box("Rubric breakdown","Each of the four checks earns up to 25 points.");
      grid.append(marks);
      const keys=Object.keys(board.categories);
      const graded=people.filter(p=>keys.some(k=>p.parts[k]?.[1]));
      if (graded.length) {
        const layout=structuredClone(board.layouts.parts);
        layout.xaxis={...layout.yaxis,type:"linear",range:[0,26],tickvals:[0,5,10,15,20,25],title:{text:"Rubric points"}};
        layout.yaxis={...board.layouts.parts.xaxis,title:{text:""},type:"category",autorange:"reversed",
          categoryorder:"array",categoryarray:keys.map(k=>board.categories[k]),tickmode:"array",tickvals:keys.map(k=>board.categories[k]),
          ticktext:keys.map(k=>escapePlot(board.categories[k]).replace(" ","<br>"))};
        const traces=makeTraces(people,keys,"parts",k=>board.categories[k],true,"points")
          .filter((_,i)=>graded.includes(people[i]));
        plot(marks,layout,traces,{height:350});
      } else marks.append(element("p","No rubric scores are available for this selection.","nv-note"));
      marks.append(table(["Check",...people.map(p=>p.label)],keys.map(k=>[board.categories[k],...people.map(p=>cellText(p.parts[k],p))])));
    }
    const shares=box("Concentration of failures","Each share divides the highest one or five source counts by that submission’s total. The AI mean averages individual shares with available values.");
    grid.append(shares);
    const shareKeys=["top1","top5"];
    const availableShares=people.flatMap(p=>shareKeys.map(k=>p.stats[k]).filter(c=>c?.[1]).map(c=>c[0]));
    if (availableShares.length) {
      const layout=structuredClone(board.layouts.shares);
      layout.yaxis={...layout.yaxis,title:{text:"Share of failures"},range:[0,Math.max(100,...availableShares)*1.03],ticksuffix:"%"};
      plot(shares,layout,makeTraces(people,shareKeys,"stats",k=>k==="top1"?"Top source":"Top five",false,"%"),{height:350});
    } else shares.append(element("p","No shares are available. A share requires a source count and a positive reported total.","nv-note"));
    const sources=box("Supporting evidence");
    for (const person of people) {
      const output = person.kind==="reference" ? reference : rawById.get(person.id)?.output;
      evidence(sources,person,output);
    }
    if (sources.querySelector("details")) stage.append(sources);
    const materials=element("div",null,"nv-grid");
    for (const person of people) participantDetails(materials,person,rawById.get(person.id));
    if (materials.childElementCount) stage.append(materials);
  }
  window.showResults = function(container, bundle) {
    installStyle(); removePlots(container); container.replaceChildren();
    const root = element("div",null,"nv-dashboard"); container.append(root);
    const board=bundle?.dashboard;
    if (!board) {root.append(element("p","The comparison data is unavailable. Reopen results after grading."));return;}
    const names=chartNames(board.entities);
    const people=board.entities.map((person,i)=>({...person,label:names[i]}));
    if (!people.length) {root.append(element("p","No graded submissions yet."));return;}
    const reference=people.find(p=>p.kind==="reference");
    const average=people.find(p=>p.kind==="average");
    const rawById=new Map((bundle.participants||[]).map(p=>[p.id,p]));
    const participants=people.filter(p=>p.kind!=="reference" && p.kind!=="average");
    let a=reference || participants[0] || people[0], b=reference ? null : (average && average!==a ? average : null);
    const controls=box("Choose a comparison", reference
      ? "Start with the answer key, then choose a submission to see where its results agree or differ."
      : "Explore one submission, compare two entries, or compare a participant with the AI average.");
    const selectors=element("div",null,"nv-controls"); controls.append(selectors); root.append(controls);
    const stage=element("div",null,"nv-body");root.append(stage);
    const byId=new Map(people.map(p=>[String(p.id),p]));
    const all=people.map(p=>[String(p.id),p.label]);
    const firstField=selectField("First entry",all,String(a.id),id=>{
      const next=byId.get(id);
      if (b===next) b=a;
      a=next;refresh();
    });
    const secondField=selectField("Compare with",[], "",id=>{
      b=byId.get(id)||null;refresh();
    });
    const firstInput=firstField.querySelector("select"), secondInput=secondField.querySelector("select");
    const swap=button("Swap entries",()=>{[a,b]=[b,a];refresh();});
    selectors.append(firstField,secondField,swap);
    function refresh() {
      firstInput.value=String(a.id);
      if (secondInput.dataset.first!==String(a.id)) {
        const options=all.filter(([id])=>id!==String(a.id)).map(([id,name])=>new Option(name,id));
        secondInput.replaceChildren(new Option("Single entry",""),...options);
        secondInput.dataset.first=String(a.id);
      }
      secondInput.value=b?String(b.id):"";
      swap.hidden=!b;
      renderPair(stage,board,b?[a,b]:[a],rawById,bundle.reference);
    }
    refresh();
    if (participants.length) {
      const overview=box("All submissions");
      root.append(overview);
      const grades=participants.filter(p=>p.kind==="ai" && p.stats.score[1]).map(p=>p.stats.score[0]);
      if (grades.length) {
        const sum=grades.reduce((acc,v)=>acc+v,0);
        const perfect=grades.filter(v=>v===100).length;
        overview.append(element("p", "Across " + grades.length + " graded AI run" + (grades.length===1?"":"s") + ", scores ranged from " + display([Math.min(...grades),1],"%") + " to " + display([Math.max(...grades),1],"%") + ". The mean was " + display([sum/grades.length,1],"%") + "; " + perfect + " of " + grades.length + " earned full marks.", "nv-note"));
      }
      const entries=people.filter(p=>p.kind!=="reference");
      rosterChart(overview,board,entries);
      const columns=["Participant","Rubric score","Time spent solving","Reported failures","Status"];
      const values=entries.map(p=>[
        p.label,cellText(p.stats.score,p,"%"),cellText(p.stats.work,p,"s"),cellText(p.stats.failures,p),
        p.kind==="average"?"Mean of available values":rawById.get(p.id)?.status||"—"
      ]);
      if (entries.length>25) pagedRows(overview,columns,values,"participants");
      else overview.append(table(columns,values));
      metricExplorer(root, board, entries);
    }
    return () => removePlots(root);
  };
})();
