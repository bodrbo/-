(function () {
  'use strict';
  var config = window.TUNING_ZONES, current = null, editingCategory = null, saving = false;
  var modal = document.getElementById('zoneModal'), categoriesModal = document.getElementById('zoneCategoriesModal');
  // Reserve the header strip visually, while keeping task timestamps unchanged.
  function reserveZoneHeaders() {
    document.querySelectorAll('.tuning-calendar-card[data-editor]').forEach(function(card) {
      var column=card.closest('.tuning-calendar-column');
      if(!column) return;
      var start=Number(card.dataset.startMinutes), duration=Number(card.dataset.durationMinutes);
      var offset=0;
      config.zones.forEach(function(zone) {
        if(zone.employee_id!==Number(column.dataset.employeeId)) return;
        var parts=zone.start_time.split(':'), zoneStart=Number(parts[0])*60+Number(parts[1]);
        var delta=(start-zoneStart)*TUNING_PX;
        if(delta>=0 && delta<28) offset=Math.max(offset,28-delta);
      });
      var rawHeight=parseFloat(card.style.height) || duration*TUNING_PX;
      // A very short task keeps a usable click target; the heading stays above it.
      offset=Math.min(offset,Math.max(0,rawHeight-18));
      var value=offset+'px', height=rawHeight+'px';
      if(card.style.getPropertyValue('--zone-header-buffer')!==value) card.style.setProperty('--zone-header-buffer',value);
      if(card.style.getPropertyValue('--task-raw-height')!==height) card.style.setProperty('--task-raw-height',height);
    });
  }
  reserveZoneHeaders();
  var columns=document.querySelector('.tuning-calendar-columns');
  if(columns) new MutationObserver(reserveZoneHeaders).observe(columns,{subtree:true,childList:true,attributes:true,attributeFilter:['style','data-start-minutes','data-duration-minutes']});

  function error(id, text) { var el=document.getElementById(id); el.textContent=text || ''; el.hidden=!text; }
  async function post(url, data) {
    var response=await fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(data || {})});
    var result=await response.json();
    if(!response.ok || !result.ok) throw new Error(result.message || 'Не удалось сохранить изменения.');
  }
  function categoryOptions(selected) {
    var select=document.getElementById('zoneCategory'); select.replaceChildren();
    config.categories.filter(function(c){return !c.archived || (current && current.id && c.id === selected);}).forEach(function(c){
      var option=document.createElement('option'); option.value=c.id; option.textContent=c.name+(c.archived?' (удалена)':''); select.appendChild(option);
    });
    if(selected) select.value=selected;
  }
  function openZone(column, minutes, zone) {
    current=zone || {employee_id:Number(column.dataset.employeeId),work_date:config.day};
    document.getElementById('zoneEmployeeLabel').textContent=column.dataset.employeeName;
    document.getElementById('zoneStart').value=zone ? zone.start_time : quickTaskTimeLabel(minutes);
    document.getElementById('zoneEnd').value=zone ? zone.end_time : breakTimeAfter(quickTaskTimeLabel(minutes),60);
    categoryOptions(zone && zone.category_id); error('zoneError','');
    document.getElementById('zoneRemove').hidden=!zone;
    modal.hidden=false; document.body.classList.add('schedule-modal-open');
  }
  function closeZone(){modal.hidden=true; if(categoriesModal.hidden) document.body.classList.remove('schedule-modal-open');}
  document.querySelectorAll('[data-zone-close]').forEach(function(el){el.onclick=closeZone;});
  document.querySelectorAll('.tuning-calendar-column').forEach(function(column){
    column.addEventListener('contextmenu',function(event){
      if(event.target.closest('.tuning-calendar-card, .tuning-calendar-break')) return;
      event.preventDefault(); event.stopPropagation(); closeTaskStatusMenu();
      var zoneEl=event.target.closest('[data-zone-id]');
      var zone=zoneEl && config.zones.find(function(z){return z.id===Number(zoneEl.dataset.zoneId);});
      var minutes=TUNING_GRID_START+(event.clientY-column.getBoundingClientRect().top)/TUNING_PX;
      var menu=document.createElement('div');menu.className='tuning-task-status-menu';
      function item(label,callback){var b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=function(){closeTaskStatusMenu();callback();};menu.appendChild(b);}
      item(zone?'Изменить зону':'Создать зону',function(){openZone(column,minutes,zone);});
      item('Категории зон',openCategories);
      document.body.appendChild(menu);taskStatusMenu=menu;
      menu.style.left=Math.max(4,Math.min(event.clientX,innerWidth-menu.offsetWidth-4))+'px';
      menu.style.top=Math.max(4,Math.min(event.clientY,innerHeight-menu.offsetHeight-4))+'px';
    });
  });
  document.getElementById('zoneForm').onsubmit=async function(event){
    event.preventDefault(); if(saving)return; saving=true; error('zoneError','');
    try {await post(config.base+(current.id?'/'+current.id:''),Object.assign({},current,{category_id:document.getElementById('zoneCategory').value,start_time:document.getElementById('zoneStart').value,end_time:document.getElementById('zoneEnd').value}));location.reload();}
    catch(e){error('zoneError',e.message);saving=false;}
  };
  document.getElementById('zoneRemove').onclick=async function(){
    if(saving || !confirm('Удалить эту зону?'))return;saving=true;
    try{await post(config.base+'/'+current.id+'/delete');location.reload();}catch(e){error('zoneError',e.message);saving=false;}
  };
  function resetCategory(){editingCategory=null;document.getElementById('zoneCategoryName').value='';document.getElementById('categoryReset').hidden=true;document.querySelector('#zoneCategoryForm button[type=submit]').textContent='Добавить категорию';}
  function openCategories(){
    error('categoryError','');resetCategory();
    var list=document.getElementById('zoneCategoriesList');list.replaceChildren();
    config.categories.filter(function(c){return !c.archived;}).forEach(function(c){
      var row=document.createElement('div');row.className='zone-category-row';
      var name=document.createElement('span');name.textContent=c.name;name.style.borderLeft='5px solid '+c.color;row.appendChild(name);
      var edit=document.createElement('button');edit.type='button';edit.className='btn-secondary';edit.textContent='Изменить';edit.onclick=function(){editingCategory=c.id;document.getElementById('zoneCategoryName').value=c.name;document.getElementById('zoneCategoryColor').value=c.color;document.getElementById('categoryReset').hidden=false;document.querySelector('#zoneCategoryForm button[type=submit]').textContent='Сохранить';};row.appendChild(edit);
      var del=document.createElement('button');del.type='button';del.className='btn-secondary';del.textContent='Удалить';del.onclick=async function(){if(saving || !confirm('Удалить категорию из списка? Назначенные зоны сохранятся.'))return;saving=true;try{await post(config.base.replace(/zones$/,'zone-categories')+'/'+c.id+'/delete');location.reload();}catch(e){error('categoryError',e.message);saving=false;}};row.appendChild(del);list.appendChild(row);
    });
    categoriesModal.hidden=false;document.body.classList.add('schedule-modal-open');
  }
  document.getElementById('zoneManageCategories').onclick=openCategories;
  document.getElementById('categoryReset').onclick=resetCategory;
  document.getElementById('zoneCategoryForm').onsubmit=async function(event){event.preventDefault();if(saving)return;saving=true;try{await post(config.base.replace(/zones$/,'zone-categories')+(editingCategory?'/'+editingCategory:''),{name:document.getElementById('zoneCategoryName').value,color:document.getElementById('zoneCategoryColor').value});location.reload();}catch(e){error('categoryError',e.message);saving=false;}};
  function closeCategories(){categoriesModal.hidden=true;if(modal.hidden)document.body.classList.remove('schedule-modal-open');}
  document.querySelectorAll('[data-categories-close]').forEach(function(el){el.onclick=closeCategories;});
  document.addEventListener('keydown',function(event){if(event.key==='Escape'){if(!categoriesModal.hidden)closeCategories();else if(!modal.hidden)closeZone();}});
})();
