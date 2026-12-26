# SPDX-License-Identifier: AGPL-3.0-or-later
"""Log tab for the Forts replay parser."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from forts_log import LEVELS, TOPICS, analyze_log, read_log, save_log, select_rows
from replay_i18n import language


def log_tab(parent, current_replay, session):
    en = language.get()=="en"
    def ui(zh, english):
        return english if en else zh
    panel = ttk.Frame(parent, padding=14)
    parent.add(panel, text=ui("  日志翻译  ", "  Log translator  "))
    def bar():
        f=ttk.Frame(panel)
        f.pack(fill="x",pady=(0,7))
        return f
    def button(frame, zh, english, action):
        b=ttk.Button(frame,text=ui(zh,english),command=action)
        b.pack(side="left",padx=(0,6))
        return b
    title=bar()
    ttk.Label(title,text=ui("Forts 日志翻译","Forts log translator"),font=("Microsoft YaHei UI",16,"bold")).pack(side="left")
    ttk.Label(title,text=ui("    离线英译中   ·   原文与行号同步保留","    Offline English to Chinese   ·   Original lines preserved")).pack(side="left")
    controls=bar()
    mask=tk.BooleanVar(value=session.get("mask",True))
    source=tk.StringVar(value=ui("打开 log.txt 或从剪贴板粘贴日志。","Open log.txt or paste a log from the clipboard."))
    ttk.Label(panel,textvariable=source,wraplength=930).pack(anchor="w",pady=(1,8))
    toolbar=bar()
    levels={"": "全部级别",**LEVELS,"unknown":"未识别"}
    topics={"":"全部分类",**TOPICS}
    def combo(options, width, first):
        box=ttk.Combobox(toolbar,state="readonly",width=width,
            values=[ui(v,k.title() if k else first) for k,v in options.items()])
        box.current(0)
        box.pack(side="left",padx=(0,6))
        box.bind("<<ComboboxSelected>>",lambda e:apply())
        return box
    level=combo(levels,12,"All levels")
    topic=combo(topics,16,"All topics")
    term=tk.StringVar()
    entry=ttk.Entry(toolbar,textvariable=term)
    entry.pack(side="left",fill="x",expand=True,padx=(0,6))
    entry.bind("<Return>",lambda e:apply())
    button(toolbar,"搜索","Search",lambda:apply())
    button(toolbar,"重置","Reset",lambda:reset())
    bookmarks=bar()
    ttk.Label(bookmarks,text=ui("定位保存记录  ","Jump to saved replay  ")).pack(side="left")
    saved=ttk.Combobox(bookmarks,state="disabled")
    saved.pack(side="left",fill="x",expand=True,padx=(0,8))
    saved.bind("<<ComboboxSelected>>",lambda e:jump(saved.current()))
    button(bookmarks,"定位当前录像","Find current replay",lambda:find_replay())
    state=tk.StringVar()
    ttk.Label(panel,textvariable=state).pack(anchor="w",pady=(0,5))
    table=ttk.Frame(panel)
    table.pack(fill="both",expand=True)
    table.columnconfigure(0,weight=1)
    table.rowconfigure(0,weight=1)
    columns=("line","level","topic","chinese","original")
    tree=ttk.Treeview(table,columns=columns,show="headings",selectmode="browse",height=10)
    for key,label,width in zip(columns,["行号","级别","分类","中文","原文"],[64,76,115,405,350]):
        tree.heading(key,text=ui(label,key.title()))
        tree.column(key,width=width,stretch=key in ("chinese","original"),minwidth=48)
    for kind,color in (("error","#ac2626"),("warning","#905200"),("chat","#266d81"),("unknown","#676779")):
        tree.tag_configure(kind,foreground=color)
    tree.grid(row=0,column=0,sticky="nsew")
    for axis, vertical in (("y",True),("x",False)):
        scroll=ttk.Scrollbar(table,orient="vertical" if vertical else "horizontal",command=getattr(tree,axis+"view"))
        tree.configure(**{axis+"scrollcommand":scroll.set})
        scroll.grid(row=int(not vertical),column=int(vertical),sticky="ns" if vertical else "ew")
    nav=bar()
    prev=button(nav,"上一页","Previous",lambda:show(page-1))
    nxt=button(nav,"下一页","Next",lambda:show(page+1))
    pages=tk.StringVar()
    ttk.Label(nav,textvariable=pages).pack(side="left")
    detail=tk.Text(panel,height=5,wrap="word",font=("Microsoft YaHei UI",10),padx=8,pady=6,state="disabled")
    detail.pack(fill="x")
    ttk.Label(panel,text=ui("默认遮盖常见长编号及 IPv4。导出仍可能包含昵称、聊天和路径，分享前请检查。",
                             "Common long IDs and IPv4 addresses are masked by default. Check names, chat and paths before sharing.")).pack(anchor="w")
    report=None
    rows=[]
    marks=[]
    page=0
    size=500
    def warn(text):
        messagebox.showwarning(ui("日志翻译","Log translator"),text,parent=panel)
    def info(text):
        detail.config(state="normal")
        detail.delete("1.0","end")
        detail.insert("1.0",text)
        detail.config(state="disabled")
    def inspect(_=None):
        if report and tree.selection():
            row=report["rows"][int(tree.selection()[0])-1]
            info(f'中文   {row["chinese"]}\n'+ui("原文","Original")+f'   {row["original"]}')
    tree.bind("<<TreeviewSelect>>",inspect)
    def show(index):
        nonlocal page
        count=max(1,(len(rows)+size-1)//size)
        page=max(0,min(count-1,index))
        tree.delete(*tree.get_children())
        info("")
        for row in rows[page*size:(page+1)*size]:
            lv,cat=row["level"],row["topic"]
            zh=row["chinese"] if row["status"]!="unknown" else "〔暂无译文〕"
            tree.insert("","end",iid=str(row["line"]),values=(row["line"],ui(LEVELS[lv],lv),ui(TOPICS[cat],cat),zh,row["original"]),
                        tags=(lv, row["status"]))
        tree.yview_moveto(0)
        pages.set(f"{page+1} / {count}    "+ui("每页 500 行，导出包含全部筛选结果","500 lines/page. Export includes all matching lines."))
        prev.config(state="normal" if page else "disabled")
        nxt.config(state="normal" if page+1<count else "disabled")
        export.config(state="normal" if rows else "disabled")
        if rows:
            tree.selection_set(str(rows[page*size]["line"]))
    def apply():
        nonlocal rows
        if report is None:
            return
        rows=select_rows(report["rows"],list(levels)[level.current()],list(topics)[topic.current()],term.get())
        state.set(f'{len(rows):,} / {report["total_lines"]:,}   '+ "     ".join(
            f'{ui(levels[k],k.title())} {sum(r["status" if k=="unknown" else "level"]==k for r in rows):,}'
            for k in ("error","warning","unknown")))
        show(0)
    def reset():
        level.current(0)
        topic.current(0)
        term.set("")
        apply()
    def jump(i):
        if 0<=i<len(marks):
            reset()
            number=marks[i]["line"]
            show((number-1)//size)
            tree.selection_set(str(number))
            tree.see(str(number))
            inspect()
    def find_replay():
        name=current_replay()
        if not name or report is None:
            warn(ui("请先在录像页选好录像，并打开日志。","Select a replay on the replay tab and load a log."))
            return
        for i in reversed(range(len(marks))):
            if marks[i]["replay"].casefold()==name.casefold():
                saved.current(i)
                jump(i)
                return
        warn(ui("日志中没有同名录像的保存记录。","No matching replay save line in this log."))
    def refresh():
        nonlocal report,marks
        session["mask"]=mask.get()
        if "text" not in session:
            return
        path=session.get("path")
        report=analyze_log(session["text"],path or "clipboard.txt",session["encoding"],mask.get())
        marks=[r for r in report["rows"] if r["replay"]]
        saved.set("")
        saved.config(values=[f'{r["line"]}  {r["replay"]}' for r in marks],state="readonly" if marks else "disabled")
        source.set(f'{report["file"]}   ·   {report["encoding"]}   ·   '+ui("保存录像","Saved replays")+f' {len(marks)}')
        reload_btn.config(state="normal" if path else "disabled")
        apply()
    def load(path=None):
        try:
            if path:
                text,encoding=read_log(path)
            else:
                text,encoding=panel.clipboard_get(),"clipboard"
            if "\x00" in text:
                raise ValueError(ui("文件包含二进制数据，请选择文本日志。","Select a text log instead of a binary file."))
        except (OSError,ValueError,tk.TclError) as exc:
            warn(str(exc))
            return
        session.update(text=text,path=path,encoding=encoding)
        level.current(0)
        topic.current(0)
        term.set("")
        refresh()
    def choose():
        path=filedialog.askopenfilename(parent=panel,title=ui("选择 Forts 日志","Open a Forts log"),
            filetypes=[("Forts log","*.txt *.log *.dat"),(ui("所有文件","All files"),"*.*")])
        if path:
            load(Path(path))
    def save():
        folder=filedialog.askdirectory(parent=panel)
        if folder and report:
            try:
                paths=save_log(report,folder,rows)
                source.set(ui("已导出 ","Exported ")+str(paths[0])+" + JSON")
            except OSError as exc:
                warn(str(exc))
    button(controls,"打开日志","Open log",choose)
    button(controls,"粘贴日志","Paste log",lambda:load())
    reload_btn=button(controls,"重新读取","Reload",lambda:load(session.get("path")))
    export=button(controls,"导出对照","Export TXT + JSON",save)
    ttk.Checkbutton(controls,text=ui("遮盖编号和 IP","Mask IDs and IPs"),variable=mask,command=refresh).pack(side="left",padx=8)
    reload_btn.config(state="disabled")
    show(0)
    refresh()
    return panel
