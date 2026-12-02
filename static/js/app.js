document.addEventListener('DOMContentLoaded', function () {
  var side = document.getElementById('sidebar');
  var btn = document.getElementById('menuBtn');
  if (btn) btn.addEventListener('click', function () { side.classList.toggle('open'); });
  // collapsible sidebar groups (remember state)
  document.querySelectorAll('.sidebar .group').forEach(function (g) {
    var links = g.nextElementSibling, id = 'grp_' + g.textContent.trim();
    if (localStorage.getItem(id) === '0' && !links.querySelector('a.active')) links.classList.add('collapsed');
    g.addEventListener('click', function () {
      links.classList.toggle('collapsed');
      localStorage.setItem(id, links.classList.contains('collapsed') ? '0' : '1');
    });
  });
  // confirm dangerous actions
  document.querySelectorAll('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (e) { if (!confirm(f.dataset.confirm)) e.preventDefault(); });
  });
  // auto-hide flash messages
  setTimeout(function () { document.querySelectorAll('.flash').forEach(function (f) { f.style.display = 'none'; }); }, 7000);
  // live table filter
  var filter = document.getElementById('tableFilter');
  if (filter) filter.addEventListener('input', function () {
    var q = filter.value.toLowerCase();
    document.querySelectorAll('table.filterable tbody tr').forEach(function (tr) {
      tr.style.display = tr.textContent.toLowerCase().indexOf(q) > -1 ? '' : 'none';
    });
  });
  // mark everyone with the same attendance status
  document.querySelectorAll('[data-mark-all]').forEach(function (b) {
    b.addEventListener('click', function () {
      document.querySelectorAll('input[type=radio][value="' + b.dataset.markAll + '"]').forEach(function (r) { r.checked = true; });
    });
  });
  // select all checkboxes
  var all = document.getElementById('checkAll');
  if (all) all.addEventListener('change', function () {
    document.querySelectorAll('input.rowcheck').forEach(function (c) { c.checked = all.checked; });
  });
  // show / hide movement fields
  var act = document.getElementById('moveAction');
  if (act) {
    var sync = function () {
      document.getElementById('toClassBox').style.display = (act.value === 'promote' || act.value === 'demote') ? '' : 'none';
      document.getElementById('schoolBox').style.display = act.value === 'transfer' ? '' : 'none';
    };
    act.addEventListener('change', sync); sync();
  }
  // borrower type toggle (library)
  var bt = document.getElementById('borrowerType');
  if (bt) {
    var s2 = function () {
      document.getElementById('studentBox').style.display = bt.value === 'Student' ? '' : 'none';
      document.getElementById('teacherBox').style.display = bt.value === 'Teacher' ? '' : 'none';
    };
    bt.addEventListener('change', s2); s2();
  }
});
