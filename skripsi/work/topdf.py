import subprocess, time, sys, uno
from com.sun.star.beans import PropertyValue
src, out = sys.argv[1], sys.argv[2]
p = subprocess.Popen(['soffice','--headless','--invisible','--norestore','--accept=socket,host=localhost,port=2002;urp;'])
ctx = None
for _ in range(60):
    try:
        local = uno.getComponentContext()
        res = local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', local)
        ctx = res.resolve('uno:socket,host=localhost,port=2002;urp;StarOffice.ComponentContext'); break
    except Exception: time.sleep(1)
desk = ctx.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop', ctx)
def pv(n,v): x=PropertyValue(); x.Name=n; x.Value=v; return x
doc = desk.loadComponentFromURL(uno.systemPathToFileUrl(src), '_blank', 0, (pv('Hidden',True),))
for _ in range(2):
    doc.refresh()
    idx = doc.getDocumentIndexes()
    for i in range(idx.getCount()):
        x = idx.getByIndex(i)
        if x.supportsService('com.sun.star.text.ContentIndex'):
            print('TOC', x.CreateFromOutline, x.CreateFromLevelParagraphStyles, x.CreateFromMarks, x.Level)
            x.CreateFromLevelParagraphStyles = False
            x.CreateFromMarks = False
            x.CreateFromOutline = True
        if x.supportsService('com.sun.star.text.ContentIndex'):
            x.Title = ''
            x.update()
            from com.sun.star.awt.FontWeight import BOLD, NORMAL
            en = x.getAnchor().createEnumeration()
            while en.hasMoreElements():
                par = en.nextElement()
                try:
                    st = par.ParaStyleName
                except Exception:
                    continue
                cur = par.getText().createTextCursorByRange(par)
                cur.CharWeight = BOLD if st.endswith('1') else NORMAL
    doc.getTextFields().refresh()
doc.storeToURL(uno.systemPathToFileUrl(out), (pv('FilterName','writer_pdf_Export'),))
doc.close(True)
try: desk.terminate()
except Exception: pass
p.wait(timeout=30)
print('done')
