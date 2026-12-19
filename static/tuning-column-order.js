/* Move the complete employee column by dragging its heading. */
(function () {
  'use strict';
  var heads = Array.from(document.querySelectorAll('.tuning-calendar-head[data-employee-id]'));
  if (!heads.length) return;
  var columns = Array.from(document.querySelectorAll('.tuning-calendar-column'));
  var key = 'bodrbo-tuning-column-order', order = [], source = null;
  try { var saved = JSON.parse(localStorage.getItem(key) || '[]'); if (Array.isArray(saved)) order = saved.map(String); } catch (error) {}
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
      order[from] = targetId; order[to] = sourceId;
      apply();
      try { localStorage.setItem(key, JSON.stringify(order)); } catch (error) {}
      clear();
    });
    head.addEventListener('dragend', clear);
    head.querySelectorAll('img').forEach(function (image) { image.draggable = false; });
  });
})();
