/* Move the complete employee column by dragging its heading. */
(function () {
  'use strict';
  var heads = Array.from(document.querySelectorAll('.tuning-calendar-head[data-employee-id]'));
  if (!heads.length) return;
  var columns = Array.from(document.querySelectorAll('.tuning-calendar-column'));
  var settings = JSON.parse(document.getElementById('tuning-column-preferences').textContent);
  var order = settings.order.map(String), source = null, saving = false;
  var present = heads.map(function (head) { return head.dataset.employeeId; });
  // Retain absent employees in the preference, so another day's roster keeps its order.
  present.forEach(function (id) { if (!order.includes(id)) order.push(id); });
  function apply() {
    heads.concat(columns).forEach(function (element) { element.style.order = order.indexOf(element.dataset.employeeId); });
  }
  function clear() {
    heads.forEach(function (head) { head.classList.remove('is-column-source', 'is-column-target'); });
    source = null;
  }
  apply();
  heads.forEach(function (head) {
    head.draggable = true;
    head.addEventListener('dragstart', function (event) {
      if (saving || !settings.token) { event.preventDefault(); return; }
      source = head;
      head.classList.add('is-column-source');
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', head.dataset.employeeId);
    });
    head.addEventListener('dragover', function (event) {
      if (!source || source === head) return;
      event.preventDefault(); event.dataTransfer.dropEffect = 'move';
      heads.forEach(function (other) { other.classList.toggle('is-column-target', other === head); });
    });
    head.addEventListener('drop', function (event) {
      if (!source || source === head) return;
      event.preventDefault();
      var sourceId = source.dataset.employeeId, targetId = head.dataset.employeeId;
      // Swap positions, keeping all other employees where they were.
      var from = order.indexOf(sourceId), to = order.indexOf(targetId);
      var previous = order.slice();
      order[from] = targetId; order[to] = sourceId;
      apply();
      saving = true;
      fetch('/api/me/tuning-column-order', {
        method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({order: order.map(Number), token: settings.token})
      }).then(function (response) {
        return response.json().then(function (data) {
          if (!response.ok || !data.ok) throw new Error(data.message || 'Не удалось сохранить порядок колонок.');
        });
      }).catch(function (error) {
        order = previous; apply();
        showTuningNotice(error.message || 'Не удалось сохранить порядок колонок.', false);
      }).finally(function () { saving = false; });
      clear();
    });
    head.addEventListener('dragend', clear);
    head.querySelectorAll('img').forEach(function (image) { image.draggable = false; });
  });
})();
