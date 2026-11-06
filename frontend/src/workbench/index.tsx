import { Department } from './Department';
import { Messages } from './Messages';
import { Personal } from './Personal';
import { Frame, Load, useRead, V } from './shared';
import type { Bootstrap } from '../services/types';
import './workbench.css';

export function Workbench({menu,boot}:{menu:string;boot:Bootstrap}) {
  const q=useRead(()=>V('options',{menu}),[menu,boot.user]);
  const wait=<Frame id={'01-'+menu} menu="工作台" title="正在读取工作台">
    <Load {...q} retry={q.reload}>{null}</Load>
  </Frame>;
  if(!q.data||q.busy||q.error)return wait;
  const props={user:boot.user,options:q.data};
  return menu==='01'?<Personal {...props}/>:menu==='02'?<Department {...props}/>:<Messages {...props}/>;
}
