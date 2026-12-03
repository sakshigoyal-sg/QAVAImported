// QAVA Automation Studio — Flow Builder canvas adapter (Stage 1 UI transformation).
//
// Converts between the backend's canonical tree-shaped qava.flow/1 node list
// (core/automation_studio/model.py: nodes with children/then/else/recovery)
// and a flat {nodes, edges} graph for React Flow. Layout (x/y positions) is a
// presentation-only concern, computed deterministically here and never mixed
// into the persisted node schema — it round-trips through an additive,
// optional top-level `_canvas_layout` key on the flow definition that the
// backend engine and validate_definition() both ignore.
//
// Plain global-scope script (no ES modules), matching every other file under
// static/pages/ — loaded only on the Automation Studio page.

(function (root) {
  'use strict';

  var ROW_H = 96;      // vertical spacing between sequential nodes
  var COL_W = 300;      // horizontal spacing between branch columns
  var INDENT = 70;      // horizontal indent for a container's children
  var NODE_W = 240;
  var NODE_H = 58;
  var CONTAINER_HEADER_H = 40;

  var CONTAINER_TYPES = { group: 1, loop: 1, try: 1 };
  var CHILD_KEYS = ['children', 'then', 'else', 'recovery'];

  function uid(prefix) { return prefix + '_' + Math.random().toString(16).slice(2, 10); }

  // ── layout: tree -> positioned graph ───────────────────────────────────────
  // Returns { nodes: [rfNode...], edges: [rfEdge...], bottom: nextY, lastIds: [...] }
  // lastIds = the graph node id(s) that represent "flow exits this sequence here"
  // (normally one; a branch convergence can hand back more than one upstream tail,
  // but we always merge those into a single synthetic join before continuing).
  function layoutSequence(treeNodes, x, yStart, savedPositions) {
    var nodes = [];
    var edges = [];
    var y = yStart;
    var prevIds = [];

    (treeNodes || []).forEach(function (n) {
      var pos = (savedPositions && savedPositions[n.id]) || null;
      var myX = pos ? pos.x : x;
      var myY = pos && pos.y != null ? pos.y : y;

      if (CONTAINER_TYPES[n.type]) {
        var headerId = n.id;
        nodes.push({ id: headerId, type: 'qavaContainer', position: { x: myX, y: myY }, data: { node: n }, draggable: false });
        prevIds.forEach(function (p) { edges.push(edge(p, headerId)); });
        var childRes = layoutSequence(n.children || [], myX + INDENT, myY + ROW_H, savedPositions);
        nodes = nodes.concat(childRes.nodes);
        edges = edges.concat(childRes.edges);
        if (childRes.lastIds.length) edges.push(edge(headerId, childRes.nodes.length ? childRes.nodes[0].id : headerId, true));
        var afterChildrenY = childRes.nodes.length ? childRes.bottom : myY + ROW_H;

        if (n.type === 'try' && (n.recovery || []).length) {
          var recRes = layoutSequence(n.recovery, myX + INDENT, afterChildrenY + ROW_H * 0.3, savedPositions);
          nodes = nodes.concat(recRes.nodes);
          edges = edges.concat(recRes.edges);
          edges.push(edge(headerId, recRes.nodes.length ? recRes.nodes[0].id : headerId, false, 'recovery on failure'));
          afterChildrenY = Math.max(afterChildrenY, recRes.bottom);
        }
        y = afterChildrenY + ROW_H * 0.25;
        prevIds = childRes.lastIds.length ? childRes.lastIds : [headerId];
        // A container's own "exit" is really its last descendant; represent the
        // exit point as the container id too so the NEXT sibling always has a
        // single, stable anchor to connect from regardless of what's inside.
        var joinId = uid('join');
        nodes.push({ id: joinId, type: 'qavaJoin', position: { x: myX, y: y }, data: {}, draggable: false });
        prevIds.forEach(function (p) { edges.push(edge(p, joinId)); });
        prevIds = [joinId];
        y += ROW_H * 0.6;
      } else if (n.type === 'if') {
        var diamondId = n.id;
        nodes.push({ id: diamondId, type: 'qavaDecision', position: { x: myX, y: myY }, data: { node: n }, draggable: false });
        prevIds.forEach(function (p) { edges.push(edge(p, diamondId)); });
        var thenRes = layoutSequence(n.then || [], myX - COL_W / 2, myY + ROW_H, savedPositions);
        var elseRes = layoutSequence(n.else || [], myX + COL_W / 2, myY + ROW_H, savedPositions);
        nodes = nodes.concat(thenRes.nodes, elseRes.nodes);
        edges = edges.concat(thenRes.edges, elseRes.edges);
        if (thenRes.nodes.length) edges.push(edge(diamondId, thenRes.nodes[0].id, false, 'Then'));
        if (elseRes.nodes.length) edges.push(edge(diamondId, elseRes.nodes[0].id, false, 'Else'));
        var joinY = Math.max(thenRes.bottom, elseRes.bottom, myY + ROW_H * 1.4);
        var ifJoin = uid('join');
        nodes.push({ id: ifJoin, type: 'qavaJoin', position: { x: myX, y: joinY }, data: {}, draggable: false });
        var thenTail = thenRes.lastIds.length ? thenRes.lastIds : [diamondId];
        var elseTail = elseRes.lastIds.length ? elseRes.lastIds : [diamondId];
        thenTail.concat(elseTail).forEach(function (p) { edges.push(edge(p, ifJoin)); });
        prevIds = [ifJoin];
        y = joinY + ROW_H * 0.6;
      } else {
        // step / component / comment — one plain node
        nodes.push({ id: n.id, type: 'qavaStep', position: { x: myX, y: myY }, data: { node: n }, draggable: false });
        prevIds.forEach(function (p) { edges.push(edge(p, n.id)); });
        prevIds = [n.id];
        y = myY + ROW_H;
      }
    });

    return { nodes: nodes, edges: edges, bottom: y, lastIds: prevIds };
  }

  function edge(source, target, dashed, label) {
    return {
      id: 'e_' + source + '_' + target + (label ? '_' + label.replace(/\s+/g, '') : ''),
      source: source, target: target,
      type: 'smoothstep',
      label: label,
      style: dashed ? { strokeDasharray: '4 3' } : undefined,
    };
  }

  /**
   * treeToGraph(flowDefinition) -> { nodes, edges, startId, endId }
   * Pure/deterministic for a given saved _canvas_layout; never mutates defn.
   */
  function treeToGraph(defn) {
    var saved = (defn && defn._canvas_layout) || null;
    var startId = '__start__', endId = '__end__';
    var body = layoutSequence((defn && defn.nodes) || [], 400, 120, saved);
    var nodes = [{ id: startId, type: 'qavaTerminal', position: { x: 400, y: 20 }, data: { label: 'START', kind: 'start' }, draggable: false }]
      .concat(body.nodes)
      .concat([{ id: endId, type: 'qavaTerminal', position: { x: 400, y: body.bottom + 20 }, data: { label: 'END', kind: 'end' }, draggable: false }]);
    var edges = body.nodes.length
      ? [edge(startId, body.nodes[0].id)].concat(body.edges).concat(body.lastIds.map(function (p) { return edge(p, endId); }))
      : [edge(startId, endId)];
    return { nodes: nodes, edges: edges, startId: startId, endId: endId };
  }

  /**
   * graphToPositions(graphNodes) -> { [nodeId]: {x, y} } for every REAL tree
   * node id present on the graph (terminal/join synthetic ids are dropped —
   * they are re-derived from the tree shape on every layout, never stored).
   */
  function graphToPositions(graphNodes) {
    var out = {};
    (graphNodes || []).forEach(function (gn) {
      if (gn.type === 'qavaTerminal' || gn.type === 'qavaJoin') return;
      out[gn.id] = { x: gn.position.x, y: gn.position.y };
    });
    return out;
  }

  /**
   * mergeLayoutIntoDefinition(defn, graphNodes) -> new defn object (shallow
   * clone) with `_canvas_layout` updated from the current graph's positions.
   * The tree (`nodes`, and every node's own fields) is never touched — this
   * only ever adds/updates the additive, optional layout map.
   */
  function mergeLayoutIntoDefinition(defn, graphNodes) {
    var next = Object.assign({}, defn);
    next._canvas_layout = graphToPositions(graphNodes);
    return next;
  }

  root.FlowCanvasAdapter = {
    treeToGraph: treeToGraph,
    graphToPositions: graphToPositions,
    mergeLayoutIntoDefinition: mergeLayoutIntoDefinition,
    CHILD_KEYS: CHILD_KEYS,
  };
})(typeof window !== 'undefined' ? window : globalThis);
