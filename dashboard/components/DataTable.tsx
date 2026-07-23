"use client";
import {useMemo,useState} from "react";
import {createColumnHelper,flexRender,getCoreRowModel,getFilteredRowModel,getPaginationRowModel,getSortedRowModel,useReactTable} from "@tanstack/react-table";
import type {Row} from "@/lib/types";
import {formatValue,kindForField,parseFinite} from "@/lib/format";

const display=(key:string,value:unknown)=>{
  if(value===null||value===undefined||value==="")return <span className="unavailable">Unavailable</span>;
  const numeric=parseFinite(value);
  if(numeric===null||/(date|time|year|id|symbol|name|status|kind|regime|sector|message|reason|path|hash)/i.test(key))return String(value);
  return <span className="formatted-value" title={`Raw value: ${value}`} tabIndex={0}>{formatValue(numeric,kindForField(key))}</span>;
};

export function DataTable({rows,columns,caption}:{rows:Row[];columns:string[];caption:string}){
  const [filter,setFilter]=useState("");
  const defs=useMemo(()=>{const helper=createColumnHelper<Row>();return columns.map(key=>helper.accessor(row=>row[key],{id:key,header:key.replaceAll("_"," "),cell:info=>display(key,info.getValue())}))},[columns]);
  const table=useReactTable({data:rows,columns:defs,state:{globalFilter:filter},onGlobalFilterChange:setFilter,getCoreRowModel:getCoreRowModel(),getFilteredRowModel:getFilteredRowModel(),getSortedRowModel:getSortedRowModel(),getPaginationRowModel:getPaginationRowModel(),initialState:{pagination:{pageSize:15}}});
  if(!rows.length)return <div className="empty">Unavailable — the accepted source contains no records for this view.</div>;
  return <><div className="table-tools"><label><span className="sr-only">Filter {caption}</span><input className="control" value={filter} onChange={event=>setFilter(event.target.value)} placeholder={`Filter ${caption.toLowerCase()}`}/></label><details className="column-picker"><summary className="control">Columns</summary><div>{table.getAllLeafColumns().map(column=><label key={column.id}><input type="checkbox" checked={column.getIsVisible()} onChange={column.getToggleVisibilityHandler()}/>{column.id.replaceAll("_"," ")}</label>)}</div></details></div><div className="table-wrap"><table><caption className="sr-only">{caption}</caption><thead>{table.getHeaderGroups().map(group=><tr key={group.id}>{group.headers.map(header=><th key={header.id} scope="col"><button className="table-sort" onClick={header.column.getToggleSortingHandler()}>{flexRender(header.column.columnDef.header,header.getContext())}{header.column.getIsSorted()==="asc"?" ↑":header.column.getIsSorted()==="desc"?" ↓":""}</button></th>)}</tr>)}</thead><tbody>{table.getRowModel().rows.map(row=><tr key={row.id}>{row.getVisibleCells().map(cell=><td key={cell.id}>{flexRender(cell.column.columnDef.cell,cell.getContext())}</td>)}</tr>)}</tbody></table></div><div className="table-pagination"><button className="control" disabled={!table.getCanPreviousPage()} onClick={()=>table.previousPage()}>Previous</button><span>Page {table.getState().pagination.pageIndex+1} of {table.getPageCount()}</span><button className="control" disabled={!table.getCanNextPage()} onClick={()=>table.nextPage()}>Next</button></div></>;
}
