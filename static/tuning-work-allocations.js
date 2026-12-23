(function(){
 'use strict';
 var states={};
 function total(prefix){
   if(prefix==='quick') return Number(document.getElementById('quickTaskHours').value.replace(',','.'))||0;
   return Array.from(document.querySelectorAll('#taskEditorDays [name="planned_hours[]"]')).reduce(function(sum,e){return sum+(Number(e.value.replace(',','.'))||0);},0);
 }
 function split(state, equal){
   var chosen=state.rows.filter(function(r){return r.check.checked;});
   var sum=chosen.reduce(function(n,r){return n+(Number(r.hours.value.replace(',','.'))||0);},0);
   var full=total(state.prefix), used=0;
   chosen.forEach(function(r,i){
     var share=equal||!sum?1/chosen.length:(Number(r.hours.value.replace(',','.'))||0)/sum;
     var h=i===chosen.length-1?Math.max(0,Math.round((full-used)*100)/100):Math.round(full*share*100)/100;
     r.hours.value=h;used+=h;
   });
 }
 function load(prefix,orderId,existing){
   var host=document.getElementById(prefix==='quick'?'quickWorkAllocations':'editorWorkAllocations');
   var serial=(host._request||0)+1;host._request=serial;host.replaceChildren();host.hidden=!orderId;
   var state={prefix:prefix,rows:[]};states[prefix]=state;
   var initialMarker=document.createElement('input');initialMarker.type='hidden';initialMarker.name='work_allocation_present';initialMarker.value='1';host.appendChild(initialMarker);
   host.dataset.loading=orderId?'1':'0';
   if(!orderId)return;
   var loading=document.createElement('p');loading.textContent='Загрузка работ…';host.appendChild(loading);
   fetch('/schedule/tuning/orders/'+orderId+'/items',{credentials:'same-origin'}).then(function(response){if(!response.ok)throw new Error();return response.json();}).then(function(data){
     if(host._request!==serial)return;host.replaceChildren();host.dataset.loading='0';
     var marker=document.createElement('input');marker.type='hidden';marker.name='work_allocation_present';marker.value='1';host.appendChild(marker);
     var heading=document.createElement('strong');heading.textContent='Работы заказа и часы';host.appendChild(heading);
     var hint=document.createElement('p');hint.className='hint';hint.textContent='Выберите одну или несколько работ. Сумма часов должна совпадать с длительностью задачи. Для дополнительных сотрудников применяется то же соотношение.';host.appendChild(hint);
     (data.items||[]).forEach(function(item){
       var row=document.createElement('div');row.className='work-allocation-row';
       var label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.name='order_item_ids[]';check.value=item.id;
       var title=document.createElement('span');title.textContent=item.work_name;label.append(check,title);
       var hours=document.createElement('input');hours.type='text';hours.inputMode='decimal';hours.name='work_hours['+item.id+']';hours.setAttribute('aria-label','Часы: '+item.work_name);hours.placeholder='Часы';hours.disabled=true;
       var saved=(existing||[]).find(function(e){return Number(e.item_id)===Number(item.id);});
       if(saved){check.checked=true;hours.disabled=false;hours.value=Math.round(total(prefix)*saved.share*100)/100;}
       check.onchange=function(){hours.disabled=!check.checked;if(!check.checked)hours.value='';split(state,true);};
       row.append(label,hours);host.appendChild(row);state.rows.push({check:check,hours:hours});
     });
     var button=document.createElement('button');button.type='button';button.className='btn-secondary';button.textContent='Разделить поровну';button.onclick=function(){split(state,true);};host.appendChild(button);
     if(!state.rows.length){hint.textContent='В заказе нет доступных работ.';button.hidden=true;}
     if(existing&&existing.length) split(state,false);
   }).catch(function(){if(host._request!==serial)return;host.replaceChildren();var p=document.createElement('p');p.className='alert';p.textContent='Не удалось загрузить работы. Обновите страницу перед сохранением.';host.appendChild(p);});
 }
 ['quickTaskForm','taskEditorForm'].forEach(function(id){
   document.getElementById(id).addEventListener('submit',function(event){
     var host=this.querySelector('.work-allocations');
     if(host&&host.dataset.loading==='1'){
       event.preventDefault();event.stopImmediatePropagation();
       showTaskFormError(this,'Дождитесь загрузки работ заказа. Если загрузка не удалась, обновите страницу.');
     }
   },true);
 });
 window.TaskWorkAllocations={load:load};
 window.loadEditorWorkAllocations=function(orderId){load('editor',orderId,[]);};
 document.getElementById('quickTaskHours').addEventListener('input',function(){if(states.quick)split(states.quick,false);});
 document.getElementById('taskEditorDays').addEventListener('input',function(){if(states.editor)split(states.editor,false);});
})();
