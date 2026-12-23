"use strict";
(() => {
  const data = JSON.parse(document.getElementById("thermal-data").textContent);
  const nodes = document.querySelectorAll("[data-index]");
  for (const table of document.querySelectorAll('table')) {
    const labels = Array.from(table.tHead.rows[0].cells, cell => cell.textContent);
    for (const row of table.tBodies[0].rows) {
      Array.from(row.cells).forEach((cell, i) => { cell.dataset.label = labels[i]; });
    }
    table.classList.add('labelled');
  }
  const format = (n, unit = " mm") => n == null ? "n/a" : Number(n.toPrecision(8)) + unit;
  function select(index) {
    const row = data.temperatures[index];
    nodes.forEach(node => {
      const active = Number(node.dataset.index) === index;
      node.classList.toggle("active", active);
      (node.querySelector("button") || node).setAttribute("aria-pressed", String(active));
    });
    document.getElementById("temperature").textContent = row.temperature_c + " °C";
    const badge = document.querySelectorAll("#cases .badge")[index];
    document.getElementById("verdict").replaceChildren(badge.cloneNode(true));
    const readings = [
      ["Critical pair", row.critical_pair], ["Pose · t", format(row.critical_pose_t, "")],
      ["Minimum nominal gap", format(row.min_gap_mm)],
      ["Pair thermal allowance", format(row.critical_allowance_mm)],
      ["Maximum overlap", format(row.max_overlap_mm3, " mm³")],
      ["Worst-case margin", format(row.worst_case_margin_mm)]
    ];
    if (row.signed_radial_gap_mm != null) readings.push(["Signed radial gap", format(row.signed_radial_gap_mm)]);
    const inspector = document.getElementById("inspector");
    inspector.replaceChildren();
    for (const [key, value] of readings) {
      const term = document.createElement("dt"), amount = document.createElement("dd");
      term.textContent = key;
      amount.textContent = value;
      inspector.append(term, amount);
    }
  }
  nodes.forEach(node => {
    const activate = () => select(Number(node.dataset.index));
    for (const event of ["click", "mouseenter", "focusin"]) node.addEventListener(event, activate);
    if (node.matches(".point")) node.addEventListener("keydown", event => {
      if (["Enter", " "].includes(event.key)) { event.preventDefault(); activate(); }
    });
  });
  select(data.temperatures_c.indexOf(data.critical_temperature_c));
})();
