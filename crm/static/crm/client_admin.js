// Add/Change Client admin page:
//  - "Lead list" filters the Lead dropdown to the people on that list
//  - a search box filters the Lead dropdown as you type
//  - picking a lead fills in first name, last name, phone, email and company
(function () {
  "use strict";

  var FIELDS = ["first_name", "last_name", "phone", "email", "company"];

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    var listSel = document.getElementById("id_lead_list");
    var leadSel = document.getElementById("id_lead");
    if (!listSel || !leadSel) return;

    // The JSON endpoint lives next to this page: .../admin/crm/client/lead-options/
    var base = window.location.pathname.replace(/\/(add|\d+\/change)\/?$/, "/");
    var url = base + "lead-options/";
    var keep = leadSel.value; // this client's current lead when editing
    var leads = {}; // id -> details
    var allOptions = []; // [{id, label}] for the current list

    // Search box above the Lead dropdown
    var search = document.createElement("input");
    search.type = "search";
    search.id = "lead-search";
    search.placeholder = "Type to search this list…";
    search.className = "vTextField";
    search.style.display = "block";
    search.style.marginBottom = "6px";
    leadSel.parentNode.insertBefore(search, leadSel);

    function render(filter) {
      var current = leadSel.value;
      var q = (filter || "").trim().toLowerCase();
      leadSel.innerHTML = "";
      var blank = document.createElement("option");
      blank.value = "";
      blank.textContent = "---------";
      leadSel.appendChild(blank);
      var shown = 0;
      allOptions.forEach(function (o) {
        var d = leads[o.id] || {};
        var hay = (o.label + " " + (d.phone || "") + " " + (d.email || "") + " " + (d.company || "")).toLowerCase();
        if (q && hay.indexOf(q) === -1 && String(o.id) !== current) return;
        var opt = document.createElement("option");
        opt.value = o.id;
        opt.textContent = o.label;
        leadSel.appendChild(opt);
        shown++;
      });
      leadSel.value = current;
      if (leadSel.value !== current) leadSel.value = "";
      search.title = shown + " shown";
    }

    function load() {
      var params = new URLSearchParams();
      if (listSel.value) params.set("list", listSel.value);
      if (keep) params.set("keep", keep);
      leadSel.disabled = true;
      fetch(url + "?" + params.toString(), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          leads = {};
          allOptions = (data.leads || []).map(function (l) {
            leads[l.id] = l;
            return { id: String(l.id), label: l.label };
          });
          render(search.value);
        })
        .catch(function () { /* leave the dropdown as it was */ })
        .finally(function () { leadSel.disabled = false; });
    }

    function fill() {
      var d = leads[leadSel.value];
      if (!d) return; // cleared: keep whatever was typed
      FIELDS.forEach(function (f) {
        var input = document.getElementById("id_" + f);
        if (input) input.value = d[f] || "";
      });
    }

    listSel.addEventListener("change", function () { search.value = ""; load(); });
    search.addEventListener("input", function () { render(search.value); });
    leadSel.addEventListener("change", fill);

    load();
  });
})();
