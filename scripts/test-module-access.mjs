import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const modules = new Map();
function moduleUrl(name) {
  if (modules.has(name)) return modules.get(name);
  const source = readFileSync(new URL(`../artifacts/erp-ui/src/lib/${name}.ts`, import.meta.url), 'utf8');
  let code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } }).outputText;
  code = code.replace(/from ['"]@\/lib\/([^'"]+)['"]/g, (_, dependency) => `from '${moduleUrl(dependency)}'`);
  const url = `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`;
  modules.set(name, url);
  return url;
}
const { evaluateWorkspaceRouteAccess } = await import(moduleUrl('workspace-access'));
const { STATIC_NAV } = await import(moduleUrl('roles'));
const canAccess = (path, activeModuleSlugs, permissions) => evaluateWorkspaceRouteAccess({
  path, role: 'operator', activeModuleSlugs, permissions, isPermissionDrivenRole: true,
}).allowed;

assert.equal(canAccess('/records', [], ['SL_Records.view_document']), false);
assert.equal(canAccess('/records', ['records'], []), false);
assert.equal(canAccess('/records', ['records'], ['SL_Records.view_document']), true);
assert.equal(canAccess('/records/configuration', ['records'], ['SL_Records.view_document']), false);
assert.equal(canAccess('/records/configuration', ['records'], ['SL_Records.view_document', 'SL_Records.manage_record_configuration']), true);
assert.equal(canAccess('/projects', ['projects'], ['SL_Projects.view_project']), false);
assert.equal(canAccess('/projects', ['projects-tasks'], ['SL_Projects.view_project']), true);
assert.equal(canAccess('/projects/tasks/42', ['projects-tasks'], ['SL_Projects.view_own_projecttask']), true);
assert.equal(canAccess('/services/overview', ['projects'], ['SL_Projects.view_project_dashboard']), false);
assert.equal(canAccess('/services/overview', ['projects-tasks'], ['SL_Projects.view_project_dashboard']), true);
assert.ok(STATIC_NAV.some(section => section.key === 'records'));
assert.ok(STATIC_NAV.some(section => section.key === 'projects-tasks' && section.items.some(item => item.path === '/projects/tasks')));
assert.ok(!STATIC_NAV.some(section => section.title === 'Projects & Services'));
console.log('Module access and canonical project navigation checks passed.');
