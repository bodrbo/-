(function () {
  'use strict';
  var source = document.getElementById('contract-clause-data');
  var editor = document.getElementById('contract-clause-editor');
  var hidden = document.getElementById('contract-clauses-json');
  if (!source || !editor || !hidden) return;
  var clauses = JSON.parse(source.textContent);
  function sync() {
    hidden.value = JSON.stringify(clauses);
    document.getElementById('contract-signatures-number').textContent =
      (clauses.length + 1) + '. Реквизиты и подписи сторон (формируется автоматически)';
    document.getElementById('contract-clause-add').disabled = clauses.length >= 100;
  }
  function button(label, action, disabled) {
    var element = document.createElement('button');
    element.type = 'button'; element.className = 'btn-secondary';
    element.textContent = label; element.disabled = !!disabled;
    element.addEventListener('click', action); return element;
  }
  function render(focusIndex) {
    editor.replaceChildren();
    clauses.forEach(function (text, index) {
      var block = document.createElement('div'); block.className = 'contract-clause-row';
      var label = document.createElement('label'); label.textContent = 'Пункт ' + (index + 1);
      var input = document.createElement('textarea');
      input.id = 'contract-clause-' + index; label.htmlFor = input.id;
      input.value = text; input.rows = 5; input.maxLength = 12000;
      input.addEventListener('input', function () { clauses[index] = input.value; sync(); });
      var actions = document.createElement('div'); actions.className = 'contract-clause-actions';
      actions.appendChild(button('Выше', function () {
        var previous = clauses[index - 1]; clauses[index - 1] = clauses[index]; clauses[index] = previous;
        render(index - 1);
      }, index === 0));
      actions.appendChild(button('Ниже', function () {
        var next = clauses[index + 1]; clauses[index + 1] = clauses[index]; clauses[index] = next;
        render(index + 1);
      }, index === clauses.length - 1));
      actions.appendChild(button('Добавить после', function () {
        clauses.splice(index + 1, 0, ''); render(index + 1);
      }, clauses.length >= 100));
      actions.appendChild(button('Удалить пункт', function () {
        if (!confirm('Удалить пункт ' + (index + 1) + '?')) return;
        clauses.splice(index, 1); render(Math.min(index, clauses.length - 1));
      }));
      block.appendChild(label); block.appendChild(input); block.appendChild(actions); editor.appendChild(block);
    });
    sync();
    if (typeof focusIndex === 'number' && focusIndex >= 0) {
      var target = document.getElementById('contract-clause-' + focusIndex); if (target) target.focus();
    }
  }
  document.getElementById('contract-clause-add').addEventListener('click', function () {
    if (clauses.length >= 100) return;
    clauses.push(''); render(clauses.length - 1);
  });
  hidden.form.addEventListener('submit', sync);
  render();
}());
