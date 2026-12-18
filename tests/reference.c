#include "reference.h"
#include <assert.h>
int main(void) {
    machine m = {0};
    response r[4];
    request q[4] = {{4,8,0,0,0,1,4,0},{2,2,0,0,1,2,4,1},
                    {3,1,0,0,2,3,4,2},{1,3,0,0,3,4,4,3}};
    assert(issue(&m,q,4,r,false,true,AUTO)==0);
    assert(issue(&m,q,4,r,true,true,EXPLICIT)==4);
    assert(m.acc[0]==32 && m.acc[1]==4 && m.acc[2]==3 && m.acc[3]==3);
    q[0]=(request){19,35,0,0,4,5,8,0};
    assert(issue(&m,q,4,r,true,true,AUTO)==1 && r[0].value==665);
    assert(m.acc[0]==32 && m.acc[3]==3);
    q[0].sign=1; q[0].a=-128; q[0].b=127;
    assert(issue(&m,q,1,r,true,true,AUTO)==1 && r[0].value==665u-16256u);
    q[0].a=128;
    assert(issue(&m,q,1,r,true,true,AUTO)==1 && r[0].error);
    q[0]=(request){127,1,0,0,0,1,8,0};
    q[1].width=8;
    assert(issue(&m,q,2,r,true,false,EXPLICIT)==2 && r[0].value==128 && !r[1].error);
    q[1].offset=0;
    assert(issue(&m,q,2,r,true,false,EXPLICIT)==2 && r[1].error);
    q[0].a=128;
    assert(issue(&m,q,2,r,true,false,AUTO)==2 && r[0].width==16 && r[1].offset==2);
    uint32_t y;
    const uint32_t expected[]={1,0xfffffffdu,2,0xffffffffu,0xfffffffdu,1,0,0xfffffffcu,0x3fffffffu,0xffffffffu};
    for(unsigned i=0;i<10;i++) assert(alu(UINT32_MAX,2,i,&y) && y==expected[i]);
    assert(!alu(0,0,10,&y));
    q[0]=(request){255,255,MAC,0,31,1,8,0};
    m.acc[31]=UINT32_MAX;
    assert(issue(&m,q,1,r,true,true,AUTO)==1 && r[0].value==65024);
    q[0].op=CLEAR_ACC;
    assert(issue(&m,q,1,r,true,true,AUTO)==1 && !m.acc[31]);
    q[0]=(request){8,1,MAC,1,0,1,4,0};
    assert(issue(&m,q,1,r,true,true,EXPLICIT)==1 && r[0].error);
    assert(issue(&m,q,1,r,true,true,AUTO)==1 && r[0].width==8);
    for(int s=0;s<=1;s++)
        for(int a=-128*s;a<256-128*s;a++)
            for(int b=-128*s;b<256-128*s;b++)
                assert(product(a,b,s)==(uint32_t)(a*b));
}
