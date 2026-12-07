// Add/Change Appointment admin page:
//  - "Find in" picks a lead list or Existing clients
//  - a search box filters the person dropdown as you type
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    var listSel = document.getElementById("id_lead_list");
    var leadSel = document.getElementById("id_lead");
    var clientSel = document.getElementById("id_client");
    if (!listSel || !leadSel || !clientSel) return;

    var rowOf = function (el) { return el.closest(".form-row") || el.parentNode; };
    var base = window.location.pathname.replace(/\/(add|\d+\/change)\/?$/, "/");
    var url = base + "people/";
    var options = [];

    var search = document.createElement("input");
    search.type = "search";
    search.id = "person-search";
    search.placeholder = "Type a name, phone, email or company…";
    search.className = "vTextField";
    search.style.display = "block";
    search.style.marginBottom = "6px";
    rowOf(listSel).querySelector("select").insertAdjacentElement("afterend", search);
    search.style.marginTop = "8px";

    function active() { return listSel.value === "clients" ? clientSel : leadSel; }

    function showRows() {
      var clients = listSel.value === "clients";
      rowOf(clientSel).style.display = clients ? "" : "none";
      rowOf(leadSel).style.display = clients ? "none" : "";
      (clients ? leadSel : clientSel).value = "";
    }

    function render() {
      var sel = active();
      var current = sel.value;
      var q = search.value.trim().toLowerCase();
      sel.innerHTML = "";
      var blank = document.createElement("option");
      blank.value = "";
      blank.textContent = "---------";
      sel.appendChild(blank);
      options.forEach(function (o) {
        var hay = (o.label + " " + (o.detail || "")).toLowerCase();
        if (q && hay.indexOf(q) === -1 && String(o.id) !== current) return;
        var opt = document.createElement("option");
        opt.value = o.id;
        opt.textContent = o.detail ? o.label + " — " + o.detail : o.label;
        sel.appendChild(opt);
      });
      sel.value = current;
      if (sel.value !== current) sel.value = "";
      // A single match gets picked for you.
      if (q && sel.options.length === 2 && !sel.value) sel.value = sel.options[1].value;
    }

    function load() {
      showRows();
      var sel = active();
      var keep = sel.value;
      sel.disabled = true;
      var params = new URLSearchParams();
      if (listSel.value) params.set("list", listSel.value);
      fetch(url + "?" + params.toString(), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          options = (data.people || []).map(function (p) { return { id: String(p.id), label: p.label, detail: p.detail }; });
          sel.value = keep;
          render();
        })
        .catch(function () {})
        .finally(function () { sel.disabled = false; });
    }

    listSel.addEventListener("change", function () { search.value = ""; load(); });
    search.addEventListener("input", render);
    load();
  });
})();
