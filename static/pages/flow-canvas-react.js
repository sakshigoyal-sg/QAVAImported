// QAVA Automation Studio — Flow Builder React Flow canvas (Stage 1 UI transformation).
//
// Scoped React usage: React/ReactDOM/@xyflow/react are mounted ONLY inside the
// Flow Builder's #fb-canvas container (see static/vendor/flow-canvas/README.md
// for why they're vendored, not CDN-loaded). Nothing else in the app uses
// React. Reuses existing global helpers from static/pages/studio.js
// (fbDescribe, fbMeta, ST_ICON, esc) rather than duplicating label/icon logic.
//
// Public API (window.FlowCanvas*): Mount(container, props), Update(container,
// props), Unmount(container). `props` = {
//   defn,              // the live flow definition (tree) — read-only here
//   selectedId,        // currently selected tree node id, or null
//   readOnly,          // boolean
//   onSelect(id),       // called on node click
//   onPaletteDrop(key), // called when a palette item is dropped on the canvas
// }

(function (root) {
  'use strict';

  var mounts = new WeakMap(); // container element -> { root, lastProps }

  function vendor() {
    var v = root.QavaFlowVendor;
    if (!v) throw new Error('QavaFlowVendor not loaded — check static/vendor/flow-canvas script tag');
    return v;
  }

  function statusBorder(n) {
    if (!n) return '#dcdce6';
    if (n.disabled) return '#dcdce6';
    var meta = (typeof fbMeta === 'function' && n.type === 'step') ? fbMeta(n.action) : null;
    var tgtMissing = meta && meta.needs_target && !(n.target && (n.target.object_id || (n.target.candidates || []).length));
    if (tgtMissing) return '#f59e0b';
    return null; // use the per-type default
  }

  var TYPE_COLOR = {
    step: '#475569', group: '#4f46e5', loop: '#059669', try: '#b45309',
    component: '#9333ea', comment: '#a16207', if: '#f59e0b',
  };

  function StepNode(h, Handle, Position, props) {
    var n = props.data.node;
    var selected = props.selected;
    var ic = (n.action && n.action.indexOf('.') >= 0) ? ['◆', '#c74634'] : ((typeof ST_ICON !== 'undefined' && ST_ICON[n.action]) || ['•', TYPE_COLOR.step]);
    if (n.type === 'component') ic = ['▣', TYPE_COLOR.component];
    if (n.type === 'comment') ic = ['✎', TYPE_COLOR.comment];
    var label = typeof fbDescribe === 'function' ? fbDescribe(n) : (n.description || n.action || n.type);
    var warn = statusBorder(n);
    return h('div', {
      className: 'qfc-node qfc-step' + (selected ? ' sel' : '') + (n.disabled ? ' dis' : '') + (warn ? ' err' : ''),
      title: label,
    },
      h(Handle, { type: 'target', position: Position.Top }),
      h('span', { className: 'qfc-ic', style: { background: ic[1] } }, ic[0]),
      h('div', { className: 'qfc-body' },
        h('div', { className: 'qfc-label' }, label),
        n.mutating ? h('span', { className: 'fb2-badge commit' }, 'changes data') : null,
        (typeof fbMeta === 'function' && n.type === 'step' && (fbMeta(n.action) || {}).is_assertion) ? h('span', { className: 'fb2-badge check' }, 'check') : null
      ),
      h(Handle, { type: 'source', position: Position.Bottom })
    );
  }

  function ContainerNode(h, Handle, Position, props) {
    var n = props.data.node;
    var color = TYPE_COLOR[n.type] || TYPE_COLOR.group;
    var title = n.type === 'loop'
      ? 'Repeat: ' + (n.mode === 'times' ? (n.count || 1) + ' times' : n.mode === 'rows' ? 'for each data row' : n.mode === 'until' ? 'until the condition is met' : 'while element is visible')
      : n.type === 'try' ? 'Try: ' + (n.description || '') : 'Stage: ' + (n.name || '');
    return h('div', { className: 'qfc-node qfc-container' + (props.selected ? ' sel' : ''), style: { borderColor: color } },
      h(Handle, { type: 'target', position: Position.Top }),
      h('div', { className: 'qfc-container-head', style: { background: color } }, title),
      h(Handle, { type: 'source', position: Position.Bottom })
    );
  }

  function DecisionNode(h, Handle, Position, props) {
    var n = props.data.node;
    var c = n.condition || {};
    var label = c.kind === 'variable_equals' ? (c.variable + " = '" + (c.equals || '') + "'")
      : c.kind === 'variable_not_empty' ? (c.variable + ' has a value')
      : ((c.kind === 'element_absent' ? 'not shown: ' : 'shown: ') + ((c.target && (c.target.description || (c.target.candidates && c.target.candidates[0] && c.target.candidates[0].value))) || '…'));
    return h('div', { className: 'qfc-node qfc-decision' + (props.selected ? ' sel' : '') },
      h(Handle, { type: 'target', position: Position.Top }),
      h('div', { className: 'qfc-diamond' },
        h('div', { className: 'qfc-diamond-inner' },
          h('b', null, n.description || 'Decision'),
          h('small', null, label)
        )
      ),
      h(Handle, { type: 'source', position: Position.Bottom, id: 'out' })
    );
  }

  function JoinNode(h, Handle, Position) {
    return h('div', { className: 'qfc-join' },
      h(Handle, { type: 'target', position: Position.Top, style: { opacity: 0 } }),
      h(Handle, { type: 'source', position: Position.Bottom, style: { opacity: 0 } })
    );
  }

  function TerminalNode(h, Handle, Position, props) {
    var isStart = props.data.kind === 'start';
    return h('div', { className: 'qfc-terminal ' + (isStart ? 'qfc-start' : 'qfc-end') },
      isStart ? null : h(Handle, { type: 'target', position: Position.Top }),
      props.data.label,
      isStart ? h(Handle, { type: 'source', position: Position.Bottom }) : null
    );
  }

  function buildApp(container, initialProps) {
    var v = vendor();
    var React = v.React, lib = v.ReactFlowLib;
    var h = React.createElement;
    var Handle = lib.Handle, Position = lib.Position;

    var nodeTypes = {
      qavaStep: function (p) { return StepNode(h, Handle, Position, p); },
      qavaContainer: function (p) { return ContainerNode(h, Handle, Position, p); },
      qavaDecision: function (p) { return DecisionNode(h, Handle, Position, p); },
      qavaJoin: function (p) { return JoinNode(h, Handle, Position); },
      qavaTerminal: function (p) { return TerminalNode(h, Handle, Position, p); },
    };

    function App(props) {
      var graph = FlowCanvasAdapter.treeToGraph(props.defn);
      var nodesWithSel = graph.nodes.map(function (n) {
        var isSel = props.selectedId && n.data && n.data.node && n.data.node.id === props.selectedId;
        // A11Y-020: every focusable node gets an accessible name (React Flow's ariaLabel),
        // so a keyboard / screen-reader user hears "Step 3: Click Submit" rather than nothing.
        var dn = n.data && n.data.node;
        var aria = n.type === 'qavaTerminal' ? (n.data.label || '') + ' of flow'
          : n.type === 'qavaJoin' ? 'Branches join'
          : dn ? ((dn.type === 'step' ? 'Step' : dn.type.charAt(0).toUpperCase() + dn.type.slice(1)) + ': ' +
                  (typeof fbDescribe === 'function' ? fbDescribe(dn) : (dn.description || dn.action || dn.name || '')) +
                  (dn.mutating ? ' (changes data)' : '') + (dn.disabled ? ' (disabled)' : '') + (isSel ? ' (selected)' : ''))
          : '';
        return Object.assign({}, n, { selected: !!isSel, ariaLabel: aria, focusable: n.type !== 'qavaJoin' });
      });
      var selectable = {};
      graph.nodes.forEach(function (n) { selectable[n.id] = n.type !== 'qavaTerminal' && n.type !== 'qavaJoin'; });
      // A11Y-020: Enter or Space on a focused node selects it, exactly like a click,
      // so the inspector (edit / move up / move down / duplicate / delete) is reachable
      // without a pointer. React Flow's own keyboard selection does not call onNodeClick.
      var onKeyDown = function (evt) {
        if (evt.key !== 'Enter' && evt.key !== ' ') return;
        var el = evt.target && evt.target.closest ? evt.target.closest('.react-flow__node') : null;
        if (!el) return;
        var id = el.getAttribute('data-id');
        if (!selectable[id]) return;
        evt.preventDefault();
        if (props.onSelect) props.onSelect(id);
      };
      var onNodeClick = function (_evt, node) {
        if (node.type === 'qavaTerminal' || node.type === 'qavaJoin') return;
        if (props.onSelect) props.onSelect(node.id);
      };
      var onPaneClick = function () { if (props.onSelect) props.onSelect(null); };
      var onDragOver = function (evt) { evt.preventDefault(); evt.dataTransfer.dropEffect = 'copy'; };
      var onDrop = function (evt) {
        evt.preventDefault();
        var data = (evt.dataTransfer.getData('text/plain') || '');
        if (data.indexOf('new:') === 0 && props.onPaletteDrop) props.onPaletteDrop(data.slice(4));
      };

      return h('div', {
        className: 'qfc-wrap', onDragOver: onDragOver, onDrop: onDrop, onKeyDown: onKeyDown,
        role: 'group', 'aria-label': 'Flow canvas. Tab to a step and press Enter to select it, then edit, move or delete it in the inspector. The Step list tab shows the same flow as a table.',
        style: { width: '100%', height: '100%' },
      },
        h(lib.ReactFlow, {
          nodes: nodesWithSel,
          edges: graph.edges,
          nodeTypes: nodeTypes,
          onNodeClick: onNodeClick,
          onPaneClick: onPaneClick,
          nodesDraggable: false,
          nodesConnectable: false,
          elementsSelectable: !props.readOnly,
          fitView: true,
          minZoom: 0.2,
          maxZoom: 1.5,
          proOptions: { hideAttribution: true },
        },
          h(lib.Background, { gap: 16, size: 1, color: '#e7e7ef' }),
          h(lib.Controls, { showInteractive: false }),
          h(lib.MiniMap, { pannable: true, zoomable: true, nodeStrokeWidth: 2 })
        )
      );
    }

    var rootEl = v.ReactDOM.createRoot(container);
    rootEl.render(h(lib.ReactFlowProvider, null, h(App, initialProps)));
    return { reactRoot: rootEl, Comp: App, h: h, lib: lib };
  }

  function Mount(container, props) {
    if (mounts.has(container)) Unmount(container);
    var built = buildApp(container, props);
    mounts.set(container, { reactRoot: built.reactRoot, h: built.h, lib: built.lib, Comp: built.Comp });
  }

  function Update(container, props) {
    var m = mounts.get(container);
    if (!m) { Mount(container, props); return; }
    m.reactRoot.render(m.h(m.lib.ReactFlowProvider, null, m.h(m.Comp, props)));
  }

  function Unmount(container) {
    var m = mounts.get(container);
    if (!m) return;
    try { m.reactRoot.unmount(); } catch (e) { /* already gone */ }
    mounts.delete(container);
  }

  root.FlowCanvasMount = Mount;
  root.FlowCanvasUpdate = Update;
  root.FlowCanvasUnmount = Unmount;
})(typeof window !== 'undefined' ? window : globalThis);
