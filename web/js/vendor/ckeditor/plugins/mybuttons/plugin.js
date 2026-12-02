CKEDITOR.plugins.add( 'mybuttons',
{
	init : function( editor )
	{
		var pluginName = 'mybuttons';

		editor.addCommand('mybuttons', {
			exec: function(editor) {
				// editor.attachStyleStateChange;
				// var n = function(q, r, s, t) {
				// 	var u = new a.style(t);
				// 	m.attachStyleStateChange(u, function(v) {
				// 		! m.readOnly && m.getCommand(s).setState(v);
				// 	});
				// 	m.addCommand(s, new a.styleCommand(u));
				// 	m.ui.addButton(q, {
				// 		label: r,
				// 		command: s
				// 	});
				// },
				// o = m.config,
				// p = m.lang;
				// n('Bold', p.bold, 'bold', o.coreStyles_bold);
				
				// var u = new a.style(t);
				
				// m.addCommand(s, new a.styleCommand(u));
				
				// var selection = editor.getSelection();
				// var ranges = selection.getRanges();
				// var range = ranges[0];
				// var selectedElement = range.startContainer;
				// var span = new CKEDITOR.dom.element('span');
				// span.setStyle('color', '#777');
				// editor.insertElement(span);
				// span.append(selectedElement.clone());
				// // 先克隆选中元素
				// var selectedElementClone = selectedElement.clone();
				// // 插入克隆的元素
				// span.append(selectedElementClone);
				// // 移动选择范围到span内
				// range.moveToPosition(selectedElementClone, CKEDITOR.POSITION_AFTER_START);
			}
		});
		
		editor.ui.addButton('mybuttons', {
			label : '绿色',
			icon : 'images/music.gif',
			command : pluginName
		});
	}
} );
