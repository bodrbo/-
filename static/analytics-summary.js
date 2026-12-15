(function () {
  var mode = document.getElementById('summary-period-mode');
  if (!mode) return;
  var form = mode.form;
  function updateFields() {
    form.querySelectorAll('[data-period-fields]').forEach(function (group) {
      var active = group.dataset.periodFields === mode.value;
      group.hidden = !active;
      group.querySelectorAll('input, select').forEach(function (input) {
        input.disabled = !active;
      });
    });
  }
  mode.addEventListener('change', updateFields);
  var start = form.elements.date_from;
  var end = form.elements.date_to;
  function validateRange() {
    end.setCustomValidity(!start.disabled && start.value && end.value && start.value > end.value
      ? 'Дата окончания должна быть не раньше даты начала.' : '');
  }
  start.addEventListener('input', validateRange);
  end.addEventListener('input', validateRange);
  mode.addEventListener('change', validateRange);
  updateFields();
  validateRange();
})();
