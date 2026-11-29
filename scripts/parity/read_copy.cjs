'use strict';
const fs = require('node:fs');
const crypto = require('node:crypto');
const ts = require('../../clients/vscode/node_modules/typescript');

function extract(source, file) {
  const ast = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
  const issues = [];
  const bindings = [];
  const exports = [];
  const extensions = [];
  const location = (start, end) => {
    const {line, character} = ast.getLineAndCharacterOfPosition(start);
    return {start, end, line: line + 1, column: character + 1};
  };
  const at = n => location(n.getStart(ast), n.end);
  function issue(kind, n, detail) {
    issues.push({kind, at:at(n), detail});
  }
  function value(n) {
    const make = (kind, detail) => ({kind, at:at(n), ...detail});
    if (ts.isParenthesizedExpression(n)) return make('group', {inner:value(n.expression)});
    if (ts.isStringLiteralLike(n)) return make('string', {value:n.text});
    if (ts.isNumericLiteral(n)) return make('number', {value:n.getText(ast)});
    if (ts.isIdentifier(n)) return make('reference', {name:n.text});
    if (ts.isArrayLiteralExpression(n)) return make('array', {items:n.elements.map(value)});
    if (ts.isTemplateExpression(n)) {
      const parts = [value(n.head)];
      for (const s of n.templateSpans) {
        parts.push({kind:'slot', at:at(s.expression), expression:s.expression.getText(ast), syntax:value(s.expression)});
        parts.push(value(s.literal));
      }
      return make('template',{parts});
    }
    if ([ts.SyntaxKind.TemplateHead, ts.SyntaxKind.TemplateMiddle, ts.SyntaxKind.TemplateTail].includes(n.kind)) {
      return make('text',{value:n.text});
    }
    if (ts.isConditionalExpression(n)) return make('conditional',{
      condition:value(n.condition), yes:value(n.whenTrue), no:value(n.whenFalse)});
    if (ts.isArrowFunction(n) || ts.isFunctionExpression(n) || ts.isFunctionDeclaration(n)) {
      return make('function',{parameters:n.parameters.map(p=>p.getText(ast)), body:value(n.body)});
    }
    if (ts.isObjectLiteralExpression(n)) {
      const entries = [];
      const seen = new Set();
      for (const p of n.properties) {
        if (ts.isSpreadAssignment(p)) {
          entries.push({at:at(p), spread:value(p.expression)});
          if (!ts.isIdentifier(p.expression) || !bindings.some(b=>b.name === p.expression.text)) {
            issue('unresolved-spread',p,p.expression.getText(ast));
          }
          continue;
        }
        if (ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) {
          if (ts.isIdentifier(p.name) || ts.isStringLiteralLike(p.name) || ts.isNumericLiteral(p.name)) {
            const key = p.name.text;
            if (seen.has(key)) issue('duplicate-key',p,key);
            seen.add(key);
            entries.push({key, at:at(p), value:value(p.initializer || p.name)});
            continue;
          }
        }
        issue('unresolved-member', p, ts.SyntaxKind[p.kind]);
        entries.push({at:at(p), syntax:generic(p)});
      }
      return make('object',{entries});
    }
    if (ts.isBlock(n)) issue('statement-body',n,'requires explicit control-flow port');
    return generic(n);
  }
  function generic(n) {
    const children = [];
    ts.forEachChild(n, c=>{children.push(value(c));});
    return {kind:'syntax', type:ts.SyntaxKind[n.kind], at:at(n), source:n.getText(ast), children};
  }
  function unwrap(n) {
    while (ts.isParenthesizedExpression(n)) n = n.expression;
    return n;
  }
  function scan(stmt) {
    if (ts.isVariableStatement(stmt)) {
      for (const d of stmt.declarationList.declarations) {
        if (ts.isIdentifier(d.name) && d.initializer) {
          bindings.push({name:d.name.text, at:at(d), value:value(d.initializer)});
        } else issue('unresolved-binding',d,d.getText(ast));
      }
      return;
    }
    if (ts.isFunctionDeclaration(stmt) && stmt.name && stmt.body) {
      bindings.push({name:stmt.name.text, at:at(stmt), value:value(stmt)});
      return;
    }
    if (ts.isExpressionStatement(stmt)) {
      const e = unwrap(stmt.expression);
      if (ts.isStringLiteral(e) && e.text === 'use strict') return;
      if (ts.isCallExpression(e)) {
        const f = unwrap(e.expression);
        if (ts.isFunctionExpression(f) && f.parameters.length === 1 && f.parameters[0].name.getText(ast) === 'HT') {
          for (const s of f.body.statements) scan(s);
          return;
        }
      }
      if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
        const lhs = e.left;
        if (ts.isPropertyAccessExpression(lhs) && ts.isPropertyAccessExpression(lhs.expression) &&
            lhs.expression.expression.getText(ast) === 'HT' && lhs.expression.name.text === 'copy') {
          exports.push({name:lhs.name.text, at:at(stmt), value:value(e.right)});
          return;
        }
        if ((ts.isElementAccessExpression(lhs) || ts.isPropertyAccessExpression(lhs)) &&
            ts.isIdentifier(lhs.expression) && bindings.some(b=>b.name === lhs.expression.text)) {
          extensions.push({at:at(stmt), target:value(lhs), value:value(e.right)});
          return;
        }
        if (lhs.getText(ast) === 'HT.copy' && e.right.getText(ast) === 'HT.copy || {}') return;
      }
    }
    issue('unresolved-statement',stmt,stmt.getText(ast));
  }
  for (const d of ast.parseDiagnostics) {
    issues.push({kind:'parse-error', at:location(d.start,d.start + d.length), detail:ts.flattenDiagnosticMessageText(d.messageText,'\n')});
  }
  for (const s of ast.statements) scan(s);
  if (!exports.length) issues.push({kind:'missing-export', at:location(0,0), detail:'No HT.copy namespace assigned'});
  return {file, sha256:crypto.createHash('sha256').update(source).digest('hex'), exports, bindings, extensions, issues};
}
module.exports = {extract};
if (require.main === module) {
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  const source = decoder.decode(fs.readFileSync(0));
  process.stdout.write(JSON.stringify(extract(source, process.argv[2])));
}
