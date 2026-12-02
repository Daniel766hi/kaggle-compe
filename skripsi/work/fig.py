import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
plt.rcParams['font.family']='Liberation Serif'
fig,ax=plt.subplots(figsize=(7,8.2),dpi=200); ax.set_xlim(0,100); ax.set_ylim(0,118); ax.axis('off')
def box(x,y,w,h,t,bold=False,fs=11):
    ax.add_patch(FancyBboxPatch((x-w/2,y-h/2),w,h,boxstyle="square,pad=0",fc='white',ec='black',lw=1.2))
    ax.text(x,y,t,ha='center',va='center',fontsize=fs,fontweight='bold' if bold else 'normal',wrap=True,linespacing=1.35)
def arr(x1,y1,x2,y2):
    ax.annotate('',xy=(x2,y2),xytext=(x1,y1),arrowprops=dict(arrowstyle='-|>',lw=1.1,color='black'))
box(50,108,84,13,"Representation of Feminism in Maya Angelou's Poems\nStill I Rise, Phenomenal Woman, and Caged Bird",True)
box(50,84,62,13,"Feminist Literary Criticism\n(Tyson, 2023)",True)
box(24,56,44,22,"Types of Feminist Ideology\n(RQ 1)\n\nLiberal feminism\nRadical feminism\nBlack feminism",fs=10.5)
box(76,56,44,22,"Representation of Feminism\nin the Poems (RQ 2)\n\nSpeaker's voice, diction, imagery,\nmetaphor/simile, repetition, tone",fs=10.5)
box(50,28,40,9,"Discussion",True)
box(50,9,40,9,"Findings",True)
arr(50,101.5,50,90.5)
arr(38,77.5,24,67); arr(62,77.5,76,67)
arr(24,45,42,32.5); arr(76,45,58,32.5)
arr(50,23.5,50,13.5)
plt.savefig('framework.png',bbox_inches='tight',pad_inches=0.15,facecolor='white')
