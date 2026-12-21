using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Windows.Forms;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Reflection;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("LegalAIDebate")]
[assembly: AssemblyDescription("法学 AI 辩体 · Windows x64 v1.5.1")]
[assembly: AssemblyProduct("LegalAIDebate")]
[assembly: AssemblyVersion("1.5.1.0")]
[assembly: AssemblyFileVersion("1.5.1.0")]

sealed class DebateWindow : Form {
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LegalAIDebate");
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, Text = "正在打开法学 AI 辩体…" };
    readonly Button enterWorkspace = new Button { Dock = DockStyle.Bottom, Height = 38, Visible = false, Text = "先进入工作台" };
    readonly MenuStrip menu = new MenuStrip();
    readonly ToolStripMenuItem choose = new ToolStripMenuItem("选择本机模型…");
    readonly WebView2 web = new WebView2 { Dock = DockStyle.Fill, Visible = false };
    Process backend;
    string token;
    Uri origin;
    bool closing, switching;
    public DebateWindow() {
        Text = "法学 AI 辩体";
        Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        StartPosition = FormStartPosition.Manual;
        Size = new Size(Math.Min(1440, area.Width), Math.Min(920, area.Height));
        Location = new Point(area.Left + (area.Width-Width)/2, area.Top + (area.Height-Height)/2);
        MinimumSize = new Size(390,440);
        var appMenu = new ToolStripMenuItem("应用");
        choose.Enabled = false;
        choose.Click += async (s,e) => {
            if (switching || MessageBox.Show(this,"请先保存当前工作。切换模型后需要重新登录。","选择本机模型",MessageBoxButtons.OKCancel) != DialogResult.OK) return;
            switching=true;
            try { choose.Enabled=false; web.Visible=false; status.Visible=true; status.Text="正在切换模型…";
                  origin=null; web.CoreWebView2.CookieManager.DeleteAllCookies(); await Stop(); switching=false; await Start(true); }
            catch(Exception ex) { Fail(ex.Message); } finally { switching=false; }
        };
        appMenu.DropDownItems.Add(choose);
        appMenu.DropDownItems.Add("退出",null,(s,e)=>Close()); menu.Items.Add(appMenu);
        enterWorkspace.Click += async (s,e) => {
            if (switching || backend==null) return;
            switching=true; enterWorkspace.Visible=false; choose.Enabled=false;
            status.Text="正在进入工作台…";
            try { await Stop(); switching=false; if(!closing) await Start(false, true); }
            catch(Exception ex) { Fail(ex.Message); } finally { switching=false; }
        };
        Controls.Add(web); Controls.Add(status); Controls.Add(enterWorkspace); Controls.Add(menu); MainMenuStrip=menu;
        Shown += async (s,e) => { try { await InitWeb(); await Start(false); } catch(Exception ex) { Fail(ex.Message); } };
        FormClosing += (s,e) => { closing=true; if(backend!=null) { try {backend.StandardInput.Close();}catch(IOException){} } };
    }
    async Task InitWeb() {
        bool missing=false;
        try { CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch(WebView2RuntimeNotFoundException) { missing=true; }
        if(missing) {
            status.Text="正在准备 Microsoft Edge WebView2…";
            if(MessageBox.Show(this,"需要 Microsoft Edge WebView2 来显示应用窗口。现在从微软安装运行时？","首次使用",MessageBoxButtons.OKCancel)!=DialogResult.OK)
                throw new Exception("请安装 Microsoft Edge WebView2 Runtime 后重新打开。");
            using(var setup=Process.Start(new ProcessStartInfo(Path.Combine(Root,"MicrosoftEdgeWebview2Setup.exe"),"/silent /install"){ UseShellExecute=false })) {
                await Task.Run(()=>setup.WaitForExit());
                if(setup.ExitCode!=0) throw new Exception("WebView2 安装失败，请检查网络后重新打开。");
            }
        }
        var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(Data,"WebView2"));
        var handle = web.Handle;
        await web.EnsureCoreWebView2Async(env);
        var core=web.CoreWebView2;
        core.Settings.AreDevToolsEnabled=false;
        core.Settings.IsWebMessageEnabled=false;
        core.Settings.AreHostObjectsAllowed=false;
        core.Settings.IsPasswordAutosaveEnabled=false;
        core.Settings.IsGeneralAutofillEnabled=false;
        core.NavigationStarting += (s,e)=>{Uri dest;
            e.Cancel=origin==null || !Uri.TryCreate(e.Uri,UriKind.Absolute,out dest) || dest.Scheme!=origin.Scheme || dest.Host!=origin.Host || dest.Port!=origin.Port;};
        core.FrameNavigationStarting += (s,e)=>{if(e.Uri!="about:blank" && e.Uri!="about:srcdoc") e.Cancel=true;};
        core.NewWindowRequested += (s,e)=>e.Handled=true;
        core.PermissionRequested += (s,e)=>e.State=CoreWebView2PermissionState.Deny;
        core.NavigationCompleted += (s,e)=>{if(!closing && origin!=null) {if(!e.IsSuccess) {Fail("应用页面载入失败（"+e.WebErrorStatus+"）。");return;} web.Visible=true;status.Visible=false;choose.Enabled=true;}};
    }
    static string Q(string value) { return "\""+value+"\""; }
    async Task Start(bool force, bool skipModel=false) {
        enterWorkspace.Visible=false;
        Directory.CreateDirectory(Path.Combine(Data,"logs"));
        var args="-B -X utf8 "+Q(Path.Combine(Root,"service","win_server.py"))+" "+Q(Data)+" "+Q(Path.Combine(Root,"frontend"));
        var info=new ProcessStartInfo(Path.Combine(Root,"runtime","python.exe"),args){
            UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Root,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)};
        var p=Process.Start(info);
        backend=p;
        p.ErrorDataReceived+=(s,e)=>{if(e.Data!=null) {try {File.AppendAllText(Path.Combine(Data,"logs","desktop.log"),e.Data+Environment.NewLine);}catch(IOException){} }};
        p.BeginErrorReadLine();
        byte[] bytes=new byte[32]; using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(bytes);
        token=BitConverter.ToString(bytes).Replace("-","");
        Send(p,new { token=token, chooseModel=force, skipModel=skipModel });
        await Pump(p);
    }
    void Send(Process p,object reply) {
        byte[] line=Encoding.UTF8.GetBytes(json.Serialize(reply)+"\n");
        p.StandardInput.BaseStream.Write(line,0,line.Length); p.StandardInput.BaseStream.Flush();
    }
    async Task Pump(Process p) {
        string line;
        while((line=await p.StandardOutput.ReadLineAsync())!=null) {
            if(closing || backend!=p) return;
            var m=json.Deserialize<Dictionary<string,object>>(line);
            if(Convert.ToString(m["token"])!=token || Convert.ToInt32(m["protocol"])!=1) throw new Exception("桌面启动协议不匹配。");
            enterWorkspace.Visible=false;
            switch((string)m["event"]){
              case "setup": {
                using(var entry=new TextBox{UseSystemPasswordChar=true,MaxLength=256}) {
                    for(;;){
                        if(!Ask("设置管理员密码","请为 "+m["username"]+" 设置 12 至 256 个字符的密码。",entry,"退出")){Close();return;}
                        if(entry.Text.Length>=12){Send(p,new {password=entry.Text});break;}
                    }
                } break;
              }
              case "modelChoose": {
                using(var box=new ComboBox{DropDownStyle=ComboBoxStyle.DropDownList}) {
                    var tags=new List<string>();int installed=-1;
                    foreach(Dictionary<string,object> item in (System.Collections.IEnumerable)m["options"]){
                        tags.Add((string)item["tag"]);bool have=(bool)item["installed"];
                        box.Items.Add(item["label"]+" · "+(have?"已安装":"约 "+item["gb"]+" GB"));
                        if(have && installed<0) installed=tags.Count-1;
                    }
                    box.SelectedIndex=Math.Max(0,installed);
                    bool local=(bool)m["local"];
                    string hint=(bool)m["install"]?"本机缺少 Ollama，将使用安装包内的官方版本。":"已安装的模型可直接使用。";
                    if(local) hint+="\n模型目录："+m["directory"];
                    var choice=ModelPrompt("选择本机模型",hint,box,"继续",local,Convert.ToString(m["directory"]));
                    if(choice.Item1=="ok") Send(p,new {model=tags[box.SelectedIndex]});
                    else Send(p,new {action=choice.Item1,directory=choice.Item2});
                } break;
              }
              case "modelProgress":{
                string message=(string)m["message"];
                enterWorkspace.Visible=m.ContainsKey("canSkip") && (bool)m["canSkip"];
                long total=Convert.ToInt64(m["total"]); status.Text=message+(total>0?"  "+(100.0*Convert.ToInt64(m["completed"])/total).ToString("0")+"%":"");break;
              }
              case "modelDownload": {
                string path=Convert.ToString(m["directory"]);
                var choice=ModelPrompt("下载"+m["label"],path+"\n预计下载 "+m["gb"]+" GB，磁盘可用 "+m["freeGB"]+" GB。",
                                      null,"开始下载",true,path);
                Send(p,new {action=choice.Item1=="ok"?"download":choice.Item1,directory=choice.Item2});break;
              }
              case "modelUpgrade":
                Send(p,new {action=MessageBox.Show(this,(string)m["message"],"更新 Ollama",MessageBoxButtons.OKCancel)==DialogResult.OK?"upgrade":"skip"});break;
              case "modelError": {
                var choice=ModelPrompt("模型准备",(string)m["message"],null,"重试",(bool)m["local"],"");
                Send(p,new {action=choice.Item1=="ok"?"retry":choice.Item1,directory=choice.Item2});break;
              }
              case "ready":{
                int port=Convert.ToInt32(m["port"]);if(port<1 || port>65535) throw new Exception("无效的服务端口。");
                origin=new Uri("http://127.0.0.1:"+port+"/");
                var manager=web.CoreWebView2.CookieManager;
                var cookie=manager.CreateCookie("desktop_session",token,"127.0.0.1","/");
                cookie.IsHttpOnly=true;cookie.IsSecure=false;cookie.SameSite=CoreWebView2CookieSameSiteKind.Strict;manager.AddOrUpdateCookie(cookie);
                web.CoreWebView2.Navigate(origin.AbsoluteUri);break;
              }
              case "busy": MessageBox.Show(this,"已有实例正在使用本机资料。请打开原窗口。");Close();return;
              case "error":throw new Exception(Convert.ToString(m["message"]));
            }
        }
        if(!closing && backend==p) Fail("本地服务已退出。请重开应用，或查看 "+Path.Combine(Data,"logs","desktop.log"));
    }
    Tuple<string,string> ModelPrompt(string title,string hint,Control field,string accept,bool browse,string path) {
        using(var dialog=new Form {Text=title,ClientSize=new Size(490,180),StartPosition=FormStartPosition.CenterParent,
                FormBorderStyle=FormBorderStyle.FixedDialog,MinimizeBox=false,MaximizeBox=false,AutoScaleMode=AutoScaleMode.Font}) {
            var label=new TextBox {Text=hint,ReadOnly=true,Multiline=true,BorderStyle=BorderStyle.None,
                                   ScrollBars=ScrollBars.Vertical,BackColor=dialog.BackColor};
            label.SetBounds(14,12,462,70);dialog.Controls.Add(label);
            if(field!=null){field.SetBounds(14,88,462,28);dialog.Controls.Add(field);}
            var ok=new Button {Text=accept,DialogResult=DialogResult.OK};
            ok.SetBounds(268,139,98,28); dialog.Controls.Add(ok);dialog.AcceptButton=ok;
            var later=new Button {Text="跳过 / API",DialogResult=DialogResult.Cancel};
            later.SetBounds(378,139,98,28);dialog.Controls.Add(later);dialog.CancelButton=later;
            if(browse) {
                var folder=new Button {Text="选择文件夹…"};folder.SetBounds(14,139,134,28);dialog.Controls.Add(folder);
                folder.Click+=(s,e)=>{
                    using(var picker=new FolderBrowserDialog {Description="选择模型保存位置",ShowNewFolderButton=true}) {
                        if(Directory.Exists(path)) picker.SelectedPath=path;
                        if(picker.ShowDialog(dialog)==DialogResult.OK){path=picker.SelectedPath;dialog.DialogResult=DialogResult.Yes;}
                    }
                };
            }
            var result=dialog.ShowDialog(this);
            if(field!=null)dialog.Controls.Remove(field);
            return Tuple.Create(result==DialogResult.OK?"ok":result==DialogResult.Yes?"folder":"skip",path);
        }
    }
    bool Ask(string title,string hint,Control field,string cancel) {
        using(var dlg=new Form{ Text=title,ClientSize=new Size(440,145),FormBorderStyle=FormBorderStyle.FixedDialog,
             MinimizeBox=false,MaximizeBox=false,StartPosition=FormStartPosition.CenterParent,AutoScaleMode=AutoScaleMode.Font }){
            var label=new Label{ Text=hint,Left=14,Top=12,Width=412,Height=38 };
            field.SetBounds(14,55,412,27);
            var ok=new Button{Text="继续",Left=246,Top=101,Width=84,DialogResult=DialogResult.OK};
            var back=new Button{Text=cancel,Left=342,Top=101,Width=84,DialogResult=DialogResult.Cancel};
            dlg.Controls.AddRange(new Control[]{label,field,ok,back});dlg.AcceptButton=ok;dlg.CancelButton=back;
            dlg.Shown+=(s,e)=>field.Focus();var answer=dlg.ShowDialog(this);dlg.Controls.Remove(field);return answer==DialogResult.OK;
        }
    }
    async Task Stop(){
        var p=backend;backend=null;if(p==null)return;
        try {p.StandardInput.Close();}catch(IOException){}
        await Task.Run(()=>{if(!p.WaitForExit(10000)){p.Kill();p.WaitForExit();}});
    }
    void Fail(string error) {if(closing)return;MessageBox.Show(this,error,"法学 AI 辩体",MessageBoxButtons.OK,MessageBoxIcon.Error);Close();}
    [STAThread] static void Main() {
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        try{ Application.Run(new DebateWindow()); }
        catch(Exception e){MessageBox.Show(e.Message,"法学 AI 辩体");}
    }
}
