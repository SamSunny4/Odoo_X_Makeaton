(() => {
  const source = document.getElementById("trend-data");
  if (!source) return;
  const rows = JSON.parse(source.textContent);
  const frame = document.getElementById("trend-canvas");
  const svg = document.getElementById("trend");
  const slider = document.getElementById("trend-range");
  const output = document.getElementById("trend-readout");
  const toggle = document.getElementById("trend-toggle");
  const money = new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR", minimumFractionDigits: 0, maximumFractionDigits: 2});
  const date = value => new Date(value + "T00:00:00").toLocaleDateString("en-GB", {
    day:"numeric", month:"short", year:rows[0].start.slice(0,4) !== rows[rows.length-1].end.slice(0,4) ? "2-digit" : undefined
  });
  const label = row => row.start === row.end ? date(row.start) : date(row.start) + " – " + date(row.end);
  const totals = [];
  rows.forEach((row, i) => totals.push({
    paid: (totals[i-1]?.paid || 0) + row.paid,
    billed: (totals[i-1]?.billed || 0) + row.billed
  }));
  const count = rows.length;
  let view = count > 1 ? "total" : "bars";
  let width, plotWidth, marker, dots, series, x, y;
  const top = 14, bottom = 208, left = 65;
  function node(type, attrs, text) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", type);
    Object.entries(attrs).forEach(([k,v]) => element.setAttribute(k,v));
    if (text !== undefined) element.textContent = text;
    svg.appendChild(element);
    return element;
  }
  function inspect(index) {
    const i = Math.min(count-1, Math.max(0, index));
    slider.value = i;
    marker.setAttribute("x1", x(i));
    marker.setAttribute("x2", x(i));
    for (const [field, dot] of Object.entries(dots)) {
      dot.setAttribute("cx", x(i));
      dot.setAttribute("cy", y(series[i][field]));
    }
    const prefix = view === "total" ? "Through " + date(rows[i].end) : label(rows[i]);
    output.textContent = prefix + "  ·  " + money.format(series[i].paid/100) + " collected  ·  " +
      money.format(series[i].billed/100) + " billed";
    slider.setAttribute("aria-valuetext", output.textContent);
  }
  function draw() {
    width = svg.clientWidth;
    if (width < 100) return;
    const bars = view === "bars";
    series = bars ? rows : totals;
    svg.replaceChildren();
    svg.setAttribute("viewBox", "0 0 " + width + " 248");
    plotWidth = width - left - 22;
    const step = plotWidth / (bars ? count : count-1);
    x = i => left + (i + (bars ? 0.5 : 0)) * step;
    const peak = Math.max(...series.map(row => Math.max(row.billed,row.paid)), 1);
    const unit = 10 ** Math.floor(Math.log10(peak / 4));
    const tick = Math.max(1, Math.ceil(peak / (4 * unit)) * unit);
    y = value => bottom - value / (4 * tick) * (bottom - top);
    for (let i=0; i<=4; i++) {
      const amount = i*tick / 100;
      const text = amount >= 100000 ? "₹"+ Number((amount/100000).toFixed(2))+"L" :
        amount >= 1000 ? "₹"+ Number((amount/1000).toFixed(2))+"k" : money.format(amount);
      node("line",{x1:left,x2:width-22,y1:y(i*tick),y2:y(i*tick),class:"chart-grid"});
      node("text",{x:left-10,y:y(i*tick)+4,"text-anchor":"end"},text);
    }
    const ticks = Math.min(count, Math.max(2, Math.floor(plotWidth/85)));
    for (let t=0; t<ticks; t++) {
      const i = ticks === 1 ? 0 : Math.round(t*(count-1)/(ticks-1));
      node("text",{x:x(i), y:232, "text-anchor":i === count-1 && count>1 ? "end" : "middle"},date(rows[i].end));
    }
    dots = {};
    for (const field of ["billed","paid"]) {
      if (bars) {
        const size = Math.min(35, step * .38);
        series.forEach((row,i) => node("rect",{
          x:x(i)+(field==="paid"?-size:0), y:y(row[field]), width:size,
          height:bottom-y(row[field]), rx:Math.min(3,size/3), class:"bar-"+field
        }));
      } else {
        const points = series.map((row,i) => x(i)+","+y(row[field])).join(" ");
        node("polygon",{points:left+","+bottom+" "+points+" "+x(count-1)+","+bottom, class:"area-"+field});
        node("polyline",{points, class:"line-"+field, fill:"none","stroke-linejoin":"round"});
      }
    }
    marker = node("line",{y1:top,y2:bottom,class:"chart-marker"});
    if (!bars) for (const field of ["billed","paid"]) dots[field]=node("circle",{r:4,class:"bar-"+field});
    toggle.querySelectorAll("button").forEach(button => button.setAttribute("aria-pressed",button.dataset.view===view));
    inspect(Number(slider.value));
  }
  frame.hidden = false;
  toggle.hidden = count === 1;
  slider.hidden = count === 1;
  slider.max = count-1;
  slider.value = count-1;
  slider.addEventListener("input", () => inspect(Number(slider.value)));
  function point(event) {
    if (!marker) return;
    const position = (event.clientX-svg.getBoundingClientRect().left-left)/plotWidth;
    inspect(view==="bars" ? Math.floor(position*count) : Math.round(position*(count-1)));
  }
  svg.addEventListener("pointermove", point);
  svg.addEventListener("pointerdown", point);
  toggle.querySelectorAll("button").forEach(button => button.addEventListener("click", () => {
    view = button.dataset.view;
    draw();
  }));
  draw();
  if (window.ResizeObserver) new ResizeObserver(draw).observe(svg);
  else window.addEventListener("resize", draw);
})();
