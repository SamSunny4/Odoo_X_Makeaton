const dayFilters = document.querySelector(".day-filters");
if (dayFilters && matchMedia("(max-width: 48rem)").matches) {
  const query = new URLSearchParams(location.search);
  dayFilters.open = ["vehicle", "instructor", "status"].some(key => query.get(key));
}

// Use the existing column headings for narrow layouts, including translated labels.
// Complex tables keep their native horizontal scroll container.
for (const table of document.querySelectorAll(".table-wrap > table")) {
  if (table.tHead?.rows.length !== 1) continue;
  const headings = Array.from(table.tHead.rows[0].cells);
  if (headings.length < 5 || headings.some(cell => cell.colSpan !== 1)) continue;
  for (const body of table.tBodies) {
    for (const row of body.rows) {
      if (row.cells.length !== headings.length) continue;
      for (const cell of row.cells) {
        cell.dataset.column = headings[cell.cellIndex].textContent.trim();
        if (cell.querySelector("form, details")) cell.classList.add("row-controls");
      }
    }
  }
  table.classList.add("mobile-rows");
}
