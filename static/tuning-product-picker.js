(function(){
'use strict';
var dialog=document.getElementById('catalog-picker');if(!dialog)return;
var byId=function(id){return document.getElementById('catalog-picker-'+id);};
var selected=new Map(),products=new Map(),offset=0,sequence=0,timer,busy=false,initialized=false,oldOverflow;
var money=function(value){return Number(value).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽';};
function el(tag,text,className){var node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;}
function error(message){byId('error').textContent=message||'';byId('error').hidden=!message;}
function photoButton(product){
 var button=el('button',undefined,'catalog-picker-photo');button.type='button';
 button.disabled=!product.photo_url;button.title=product.photo_url?'Открыть фотографию товара':'Фото товара не загружено';button.setAttribute('aria-label',button.title+' '+product.name);
 if(product.photo_url){var image=el('img');image.src=product.photo_url;image.alt=product.name;image.loading='lazy';image.referrerPolicy='no-referrer';button.append(image);}else{button.append(el('span','Нет фото'));}
 button.addEventListener('click',function(){var viewer=document.getElementById('catalog-product-photo');document.getElementById('catalog-product-photo-image').src=product.photo_url;document.getElementById('catalog-product-photo-image').alt=product.name;document.getElementById('catalog-product-photo-title').textContent=product.name;viewer.showModal();});return button;
}
var photoViewer=document.getElementById('catalog-product-photo');document.getElementById('catalog-product-photo-close').addEventListener('click',function(){photoViewer.close();});photoViewer.addEventListener('click',function(event){if(event.target===photoViewer)photoViewer.close();});photoViewer.addEventListener('close',function(){document.getElementById('catalog-product-photo-image').removeAttribute('src');});
function controls(product){
 var group=el('div',undefined,'catalog-picker-quantity'),minus=el('button','−'),input=el('input'),plus=el('button','+');
 minus.type=plus.type='button';minus.setAttribute('aria-label','Уменьшить количество '+product.name);plus.setAttribute('aria-label','Увеличить количество '+product.name);
 input.type='text';input.inputMode='decimal';input.value=selected.get(product.id).quantity;input.setAttribute('aria-label','Количество '+product.name);
 function update(value){var number=Number(String(value).replace(',','.'));if(!Number.isFinite(number)||number<=0||number>1000000||Math.abs(number*1000-Math.round(number*1000))>.00001){input.setCustomValidity('Введите положительное количество, до трёх знаков после запятой');input.reportValidity();return;}input.setCustomValidity('');selected.get(product.id).quantity=number;render();}
 input.addEventListener('change',function(){update(input.value);});minus.addEventListener('click',function(){var qty=selected.get(product.id).quantity;if(qty<=1)selected.delete(product.id);else selected.get(product.id).quantity=Math.round((qty-1)*1000)/1000;render();});plus.addEventListener('click',function(){update(Number(selected.get(product.id).quantity)+1);});
 group.append(minus,input,plus);return group;
}
function word(count){return count%10===1&&count%100!==11?'товар':count%10>=2&&count%10<=4&&(count%100<12||count%100>14)?'товара':'товаров';}
function filterState(){var count=['category','warehouse','price-min','price-max','sort'].filter(function(id){return !!byId(id).value;}).length+Number(byId('stock').checked)+Number(byId('packages').checked);byId('filter-count').textContent=count;byId('filter-count').hidden=!count;byId('filter-state').textContent=byId('warehouse').value ? 'Склад: '+byId('warehouse').selectedOptions[0].textContent : count?'Применены':'Категория, склад и цена';}
function availability(product) {
 var hasWarehouse = product.warehouse_stock !== undefined;
 var total = product.stock > 0 ? product.stock + ' ' + product.unit_label : 'Нет в наличии';
 var node = el('div', hasWarehouse && product.stock > 0 ? 'Всего: ' + total : total, 'catalog-picker-availability');
 if (hasWarehouse) {
   node.append(el('small', 'На выбранном складе: ' + product.warehouse_stock + ' ' + product.unit_label));
 }
 return node;
}
function render(){
 var list=byId('list');list.replaceChildren();products.forEach(function(product){
 var row=el('div',undefined,'catalog-picker-row'+(selected.has(product.id)?' is-selected':''));var info=el('div',undefined,'catalog-picker-product');info.append(photoButton(product),el('strong',product.name),el('small',[product.sku,product.supplier].filter(Boolean).join(' · ')||'Без артикула'));row.append(info,availability(product),el('strong',money(product.sale_price)));
 if(selected.has(product.id))row.append(controls(product));else{var add=el('button','+ Выбрать','btn-secondary');add.type='button';add.addEventListener('click',function(){if(selected.size>=100){error('Можно выбрать не больше 100 товаров.');return;}selected.set(product.id,{product:product,quantity:1});render();});row.append(add);}list.append(row);
 });
 var basket=byId('basket');basket.replaceChildren();var total=0;selected.forEach(function(item,id){var row=el('div',undefined,'catalog-picker-basket-row'),info=el('div');info.append(el('strong',item.product.name),el('small',item.quantity+' × '+money(item.product.sale_price)));var remove=el('button','×','icon-btn');remove.type='button';remove.setAttribute('aria-label','Убрать '+item.product.name);remove.addEventListener('click',function(){selected.delete(id);render();});row.append(info,photoButton(item.product),controls(item.product),remove);basket.append(row);total+=item.quantity*Number(item.product.sale_price);});
 if(!selected.size)basket.append(el('p','Выберите товары в каталоге.','hint'));byId('count').textContent=selected.size;byId('count-word').textContent=word(selected.size);byId('total').textContent=money(total);byId('save').disabled=busy||!selected.size;byId('save').textContent=busy?'Добавляем…':'Добавить '+selected.size+' '+word(selected.size)+' · '+money(total);
}
async function load(more){
 filterState();var current=++sequence;if(!more){offset=0;products.clear();render();}byId('status').textContent='Загрузка…';byId('more').disabled=true;error('');
 var params=new URLSearchParams({q:byId('search').value,category:byId('category').value,warehouse:byId('warehouse').value,in_stock:byId('stock').checked?'1':'0',offset:String(offset),price_min:byId('price-min').value,price_max:byId('price-max').value,sort:byId('sort').value,show_packages:byId('packages').checked?'1':'0'});
 try{var response=await fetch(dialog.dataset.catalogUrl+'?'+params);if(!response.headers.get('content-type').includes('application/json'))throw Error('Не удалось загрузить каталог. Повторите поиск.');var data=await response.json();if(!response.ok)throw Error(data.error||'Не удалось загрузить каталог.');if(current!==sequence)return;
 if(!initialized){[['category',data.categories,'Все категории'],['warehouse',data.warehouses,'Все склады · без списания']].forEach(function(group){var select=byId(group[0]);select.replaceChildren(new Option(group[2],''));group[1].forEach(function(option){select.add(new Option(option.path||option.name,String(option.id)));});});initialized=true;}
 data.products.forEach(function(product){products.set(product.id,product);});offset+=data.products.length;render();byId('more').hidden=!data.more;byId('status').textContent=products.size?'Найдено: '+products.size+(data.more?' и ещё…':''):'Ничего не найдено. Измените поиск или фильтры.';
 }catch(err){if(current===sequence){error(err.message);byId('status').textContent='';byId('more').hidden=true;}}finally{if(current===sequence)byId('more').disabled=false;}
}
function close(){if(busy)return;dialog.close();}
document.getElementById('catalog-picker-open').addEventListener('click',function(){oldOverflow=document.body.style.overflow;document.body.style.overflow='hidden';byId('filter').open=false;dialog.showModal();if(window.matchMedia('(max-width:700px)').matches)byId('selected').open=false;load(false);byId('search').focus();});
['close','cancel'].forEach(function(id){byId(id).addEventListener('click',close);});dialog.addEventListener('cancel',function(event){if(busy)event.preventDefault();});dialog.addEventListener('close',function(){document.body.style.overflow=oldOverflow||'';sequence++;clearTimeout(timer);});dialog.addEventListener('click',function(event){if(event.target===dialog)close();});
byId('search').addEventListener('input',function(){clearTimeout(timer);sequence++;timer=setTimeout(function(){load(false);},250);});['category','warehouse','stock','price-min','price-max','sort','packages'].forEach(function(id){byId(id).addEventListener('change',function(){load(false);});});byId('more').addEventListener('click',function(){load(true);});
byId('reset').addEventListener('click',function(){clearTimeout(timer);['search','category','warehouse','price-min','price-max','sort'].forEach(function(id){byId(id).value='';});byId('stock').checked=false;byId('packages').checked=false;load(false);});
byId('manual').addEventListener('click',function(){close();window.openCreateProductModal();});
byId('save').addEventListener('click',async function(){if(busy||!selected.size)return;var invalid=dialog.querySelector('input:invalid');if(invalid){invalid.reportValidity();invalid.focus();return;}busy=true;render();error('');Array.from(dialog.querySelectorAll('button,input,select')).forEach(function(control){control.disabled=true;});try{
 var items=Array.from(selected.values()).map(function(item){return {product_id:item.product.id,quantity:item.quantity,unit_price:item.product.sale_price};});var warehouse=byId('warehouse').value;var response=await fetch(dialog.dataset.saveUrl,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items:items,warehouse_id:warehouse?Number(warehouse):null})});var data=await response.json();if(!response.ok)throw Error(data.error||'Не удалось добавить товары.');location.assign(data.redirect);location.reload();
 }catch(err){error(err.message);busy=false;Array.from(dialog.querySelectorAll('button,input,select')).forEach(function(control){control.disabled=false;});render();}});
}());
