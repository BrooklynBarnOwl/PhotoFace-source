import json,urllib.request,sys
url='http://127.0.0.1:11212/mcp'
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  raise urllib.error.URLError('PhotoFace refuses redirects from the local game API')
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
# Compatibility shim (added locally): newer inZOI builds no longer list these
# commands as their own MCP tools; they are reached through the 'cli_call'
# gateway under dotted ids, with lower-case parameter names.
LEGACY_CLI={
 'screenshot_capture':'screenshot.capture',
 'screenshot_get_last':'screenshot.get_last',
 'game_get_state':'game.get_state',
 'uimod_list':'uimod.list',
 'uimod_mount':'uimod.mount',
 'luamod_mount':'luamod.mount',
 'gameplay_list_languages':'gameplay.list_languages',
 'data_table_get_all':'data.table_get_all',
}
_native_tools=None
def _native():
 global _native_tools
 if _native_tools is None:
  _native_tools={t['name'] for t in _raw_rpc('tools/list')['result']['tools']}
 return _native_tools
def rpc(method,params=None):
 if method=='tools/call' and params and params.get('name') in LEGACY_CLI and params['name'] not in _native():
  args={k[:1].lower()+k[1:]:v for k,v in (params.get('arguments') or {}).items()}
  return _raw_rpc('tools/call',{'name':'cli_call','arguments':{'command':LEGACY_CLI[params['name']],'arguments':args}})
 result=_raw_rpc(method,params)
 if method=='tools/list' and 'cli_call' in {t['name'] for t in result.get('result',{}).get('tools',[])}:
  tools=result['result']['tools'];have={t['name'] for t in tools}
  tools+=[{'name':n,'description':'PhotoFace alias for cli_call '+c,'inputSchema':{'type':'object'}} for n,c in LEGACY_CLI.items() if n not in have]
 return result
def _raw_rpc(method,params=None):
 data={'jsonrpc':'2.0','id':1,'method':method}
 if params is not None:data['params']=params
 req=urllib.request.Request(url,json.dumps(data).encode(),{'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
 with opener.open(req,timeout=20) as r:
  raw=r.read().decode()
  if raw.startswith('event:') or raw.startswith('data:'):
   return json.loads(next(x[6:] for x in raw.splitlines() if x.startswith('data: ')))
  return json.loads(raw)
if __name__=='__main__':
 method=sys.argv[1] if len(sys.argv)>1 else 'tools/list'
 params=json.loads(sys.argv[2]) if len(sys.argv)>2 else {}
 result=rpc(method,params)
 from pathlib import Path
 Path('work/mcp-last.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 if method=='tools/list':
  ts=result.get('result',{}).get('tools',[])
  print(json.dumps([t for t in ts if any(k in t['name'] for k in ['uimod','face_shape','game_get_state','cli_help','cli_list'])],ensure_ascii=False,indent=2))
 else:print(json.dumps(result,ensure_ascii=False,indent=2))
