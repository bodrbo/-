(function() {
  var container = document.getElementById('work-container');
  var menu = document.getElementById('workTypeMenu');
  var dialog = document.getElementById('workVariantsDialog');
  var rows = document.getElementById('workVariantsRows');
  var currentRow = null;
  function read(row) {try {var values=JSON.parse(row.querySelector('.work-variants-json').value || '[]');return Array.isArray(values)?values:[];} catch(e) {return [];}}
  function sync(row) {
    var variants = read(row), index = Number(row.querySelector('.work-variant-selected').value) || 0;
    var choice = row.querySelector('.work-variant-choice');
    choice.replaceChildren();
    variants.forEach(function(v, i){var option=document.createElement('option');option.value=i;option.textContent=v.name+' · '+Number(v.price).toLocaleString('ru-RU')+' ₽';choice.appendChild(option);});
    choice.value = String(index);
    choice.classList.toggle('hidden', !variants.length);
    row.querySelector('.work-variant-trigger').textContent = variants.length ? 'Варианты ('+variants.length+') ▾' : 'Обычная ▾';
    row.querySelectorAll('.work-cost,.work-multiplier,.work-direct-price').forEach(function(input){input.readOnly=!!variants.length;});
    var name = row.querySelector('.work-name');
    name.classList.toggle('hidden', !!variants.length);
    name.readOnly = !!variants.length;
    if (!variants.length) return;
    var chosen = variants[index];
    if (!chosen) return;
    name.value = chosen.name;
    var cost = row.querySelector('.work-cost'), mult = row.querySelector('.work-multiplier'), direct = row.querySelector('.work-direct-price');
    if (cost) cost.value = chosen.cost_price;
    if (mult) mult.value = Number(chosen.cost_price) ? Number(chosen.price)/Number(chosen.cost_price) : 0;
    if (direct) direct.value = chosen.price;
    updateWorkRow(choice);
  }
  function hideMenu(){menu.classList.add('hidden');}
  function showMenu(row,x,y){currentRow=row;menu.classList.remove('hidden');menu.style.left=Math.max(0,Math.min(x,window.innerWidth-menu.offsetWidth-8))+'px';menu.style.top=Math.max(0,Math.min(y,window.innerHeight-menu.offsetHeight-8))+'px';menu.querySelector('button').focus();}
  container.addEventListener('contextmenu',function(event){if(!event.target.matches('.work-name,.work-variant-choice'))return;event.preventDefault();showMenu(event.target.closest('.work-row'),event.clientX,event.clientY);});
  container.addEventListener('click',function(event){var button=event.target.closest('.work-variant-trigger');if(!button)return;var rect=button.getBoundingClientRect();showMenu(button.closest('.work-row'),rect.left,rect.bottom);});
  container.addEventListener('change',function(event){if(!event.target.matches('.work-variant-choice'))return;var row=event.target.closest('.work-row');row.querySelector('.work-variant-selected').value=event.target.value;sync(row);});
  document.addEventListener('pointerdown',function(event){if(!menu.contains(event.target)&&!event.target.closest('.work-variant-trigger'))hideMenu();});
  document.addEventListener('keydown',function(event){if(event.key==='Escape')hideMenu();});
  window.addEventListener('scroll',hideMenu,true);
  function addVariant(variant,selected){
    var fragment=document.getElementById('workVariantTemplate').content.cloneNode(true);
    fragment.querySelector('.variant-name').value=variant.name||'';
    fragment.querySelector('.variant-cost').value=variant.cost_price===undefined?'':variant.cost_price;
    fragment.querySelector('.variant-price').value=variant.price===undefined?'':variant.price;
    fragment.querySelector('input[type=radio]').checked=selected;
    rows.appendChild(fragment);
  }
  menu.addEventListener('click',function(event){
    var button=event.target.closest('[data-work-type]');if(!button)return;hideMenu();
    if(button.dataset.workType==='normal'){
      var variants=read(currentRow),chosen=variants[Number(currentRow.querySelector('.work-variant-selected').value)];
      if(chosen && Number(chosen.cost_price)===0 && Number(chosen.price)>0 && !currentRow.querySelector('.work-direct-price')){
        alert('У выбранного варианта нулевая себестоимость. Перед переходом к обычной работе задайте ненулевую себестоимость в варианте.');return;
      }
      currentRow.querySelector('.work-variants-json').value='';currentRow.querySelector('.work-variant-selected').value='0';sync(currentRow);updateWorkRow(currentRow.querySelector('.work-name'));return;
    }
    rows.replaceChildren();document.getElementById('workVariantsError').textContent='';
    var variants=read(currentRow),selected=Number(currentRow.querySelector('.work-variant-selected').value);
    if(!variants.length){var cost=currentRow.querySelector('.work-cost'),mult=currentRow.querySelector('.work-multiplier'),direct=currentRow.querySelector('.work-direct-price');variants=[{name:'Вариант 1',cost_price:cost?Number(cost.value.replace(',','.'))||0:0,price:direct?Number(direct.value.replace(',','.'))||0:(Number((cost.value||'0').replace(',','.'))||0)*(Number((mult.value||'0').replace(',','.'))||0)},{name:'Вариант 2',cost_price:0,price:0}];}
    variants.forEach(function(v,i){addVariant(v,i===selected);});dialog.showModal();
  });
  document.getElementById('addWorkVariant').addEventListener('click',function(){if(rows.children.length<20)addVariant({},false);});
  rows.addEventListener('click',function(event){if(event.target.closest('.variant-remove')){event.target.closest('.work-variant-editor-row').remove();}});
  document.getElementById('cancelWorkVariants').addEventListener('click',function(){dialog.close();});
  document.getElementById('workVariantsEditor').addEventListener('submit',function(event){event.preventDefault();
    var editors=Array.from(rows.children),selected=editors.findIndex(function(row){return row.querySelector('input[type=radio]').checked;});
    if(editors.length<2||selected<0){document.getElementById('workVariantsError').textContent='Добавьте минимум два варианта и выберите один.';return;}
    var variants=editors.map(function(row){return {name:row.querySelector('.variant-name').value.trim(),cost_price:Number(row.querySelector('.variant-cost').value),price:Number(row.querySelector('.variant-price').value)};});
    currentRow.querySelector('.work-variants-json').value=JSON.stringify(variants);currentRow.querySelector('.work-variant-selected').value=selected;sync(currentRow);dialog.close();
  });
  container.querySelectorAll('.work-row').forEach(sync);
  new MutationObserver(function(records){records.forEach(function(record){record.addedNodes.forEach(function(node){if(node.nodeType===1&&node.matches('.work-row'))sync(node);});});}).observe(container,{childList:true});
})();
